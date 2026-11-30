"""Feed API — list ranked items, record votes and clicks, save items to the vault.

Refreshing the feed is cron-driven via `daily_sync feed`, so a page load never
triggers a fetch or an LLM call. Vote, click and save never read the vault config
(spec 006): their keyword snapshot comes from the item's stored rank_why.
"""

import asyncio
import logging
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from secondbrain.api import wiki
from secondbrain.api.dependencies import get_settings
from secondbrain.config import Settings
from secondbrain.ingestion.fetcher import detect_content_type
from secondbrain.ingestion.pipeline import IngestionJob, JobStatus
from secondbrain.models import (
    FeedItemResponse,
    FeedResponse,
    FeedSectionResponse,
    FeedVoteRequest,
    FeedVoteResponse,
    FeedWhy,
    WikiIngestResponse,
)
from secondbrain.stores.feed import FeedStore

logger = logging.getLogger(__name__)


def _origin_of(url: str) -> str:
    """ "scheme://host[:port]", lowercased, for comparing an Origin header to the UI's."""
    parts = urlsplit(url.strip().lower())
    return f"{parts.scheme}://{parts.netloc}"


def reject_cross_site(
    request: Request, settings: Annotated[Settings, Depends(get_settings)]
) -> None:
    """Refuse a browser request another site started (CSRF).

    Save and click take no body, so a cross-site page could POST them without a CORS
    preflight and start paid ingestions. Browsers mark such requests with
    `Sec-Fetch-Site`; the app's own calls (via the Next proxy) are same-origin.
    Without that header (an older browser, or a plain-HTTP origin, which browsers
    don't send it to) an `Origin` must be one of the UI's own (`ui_origins`), not
    just any local server. Non-browser clients send neither.
    """
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        if site not in ("same-origin", "none"):
            raise HTTPException(status_code=403, detail="cross-site request refused")
        return
    origin = request.headers.get("origin")
    if origin is not None and _origin_of(origin) not in {
        _origin_of(o) for o in settings.ui_origins
    }:
        raise HTTPException(status_code=403, detail="cross-site request refused")


router = APIRouter(prefix="/api/v1", tags=["feed"])

_NOT_FOUND = "Feed item not found"
_CALLBACK_ATTEMPTS = 4
_CALLBACK_BACKOFF_S = 1.0  # 1s, 2s, 4s between attempts, on top of busy_timeout
_sleep = time.sleep  # module alias, so tests can patch it without touching `time`


def _store(settings: Settings) -> FeedStore:
    return FeedStore(Path(settings.data_path) / settings.feed_db_name)


def _require_enabled(settings: Settings) -> None:
    """Every write endpoint 404s when the feed is off, matching an unknown id."""
    if not settings.feed_enabled:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)


def _with_store[T](settings: Settings, fn: Callable[[FeedStore], T]) -> T:
    store = _store(settings)
    try:
        return fn(store)
    finally:
        store.close()


async def _store_write[T](settings: Settings, fn: Callable[[FeedStore], T]) -> T:
    """Run a store write off the event loop; a DB error is a 500, never a silent drop."""
    try:
        return await asyncio.to_thread(_with_store, settings, fn)
    except sqlite3.Error as exc:
        logger.exception("Feed store write failed")
        raise HTTPException(status_code=500, detail=f"feed database error: {exc}") from exc


def _read_overviews(store: FeedStore) -> dict[str, str]:
    """Section overviews, or none of them.

    Overviews are decoration. Losing them must not cost the reader a feed that
    was otherwise read successfully.
    """
    try:
        return store.get_section_overviews()
    except Exception:
        logger.warning("Feed section overviews unreadable", exc_info=True)
        return {}


def _fetch_recent(settings: Settings) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Ranked rows plus the stored per-type section overviews.

    Never raises: a corrupt or locked feed db degrades to an empty feed rather
    than a 500, matching how the briefing and daily sync treat it. Both reads
    share one connection so the page costs a single open.
    """
    try:
        store = _store(settings)
        try:
            rows = store.get_recent(limit=settings.feed_page_limit)
            return rows, _read_overviews(store)
        finally:
            store.close()
    except Exception:
        logger.warning("Feed read failed; serving an empty feed", exc_info=True)
        return [], {}


def _parse_why(raw: str | None) -> FeedWhy | None:
    """The stored rank_why, or None when missing, malformed or the wrong shape."""
    if raw is None:
        return None
    try:
        return FeedWhy.model_validate_json(raw)
    except ValidationError:
        logger.info("Feed: unreadable rank_why %r", raw[:80])
        return None


def _to_item(row: dict[str, Any]) -> FeedItemResponse:
    return FeedItemResponse(
        id=row["id"],
        url=row["url"],
        source_label=row["source_label"],
        type=row["type"],
        title=row["title"],
        snippet=row["snippet"] or "",
        summary=row["summary"],
        score=row["score"],
        published_at=row["published_at"],
        vote=row.get("vote"),
        save_state=row.get("save_state", "none"),
        wiki_path=row.get("wiki_path"),
        save_error=row.get("save_error"),
        why=_parse_why(row.get("rank_why")),
    )


def _to_sections(
    rows: list[dict[str, Any]], overviews: dict[str, str]
) -> list[FeedSectionResponse]:
    """Group summarized items by type; unsummarized items appear only in `items`."""
    by_type: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        if row["summary"]:
            by_type.setdefault(row["type"], []).append(
                {"url": row["url"], "title": row["title"], "take": row["summary"]}
            )
    return [
        FeedSectionResponse(heading=t.upper(), items=v, overview=overviews.get(t) or None)
        for t, v in by_type.items()
    ]


@router.get("/feed", response_model=FeedResponse)
async def get_feed(settings: Annotated[Settings, Depends(get_settings)]) -> FeedResponse:
    """Ranked feed items, plus summarized sections when the daily pass produced takes."""
    if not settings.feed_enabled:
        return FeedResponse(generated=False, sections=[], items=[])
    rows, overviews = await asyncio.to_thread(_fetch_recent, settings)
    sections = _to_sections(rows, overviews)
    return FeedResponse(
        generated=bool(sections),
        sections=sections,
        items=[_to_item(row) for row in rows],
    )


@router.post(
    "/feed/{item_id}/vote",
    response_model=FeedVoteResponse,
    dependencies=[Depends(reject_cross_site)],
)
async def vote(
    item_id: int, body: FeedVoteRequest, settings: Annotated[Settings, Depends(get_settings)]
) -> FeedVoteResponse:
    """Set 👍/👎 on an item, or clear it with "none"."""
    _require_enabled(settings)
    found = await _store_write(settings, lambda s: s.set_vote(item_id, body.vote))
    if not found:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    return FeedVoteResponse(vote=None if body.vote == "none" else body.vote)


@router.post("/feed/{item_id}/click", dependencies=[Depends(reject_cross_site)])
async def record_click(
    item_id: int, settings: Annotated[Settings, Depends(get_settings)]
) -> dict[str, str]:
    """Record the first click and hand back the target URL.

    Declares no body, so a `navigator.sendBeacon` POST (text/plain) is accepted.
    """
    _require_enabled(settings)
    url = await _store_write(settings, lambda s: s.mark_clicked(item_id))
    if url is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    return {"url": url}


def _vault_relative(vault_path: Path | None, result_path: str) -> str:
    """The saved page's path relative to the vault, or its file name if it lies outside."""
    path = Path(result_path)
    if vault_path is not None:
        try:
            return path.relative_to(vault_path).as_posix()
        except ValueError:
            pass
    return path.name


def _page_exists(vault_path: Path | None, wiki_path: str | None) -> bool:
    """Is a completed save's page still in the vault?

    With no vault path configured nothing can be checked, so a completed save is
    left standing: treating it as gone would let the claim reset it, and the job
    then can't start, so the release would delete the saved state.
    """
    if vault_path is None or wiki_path is None:
        return True
    return (vault_path / wiki_path).is_file()


def _save_callback(settings: Settings, url: str, token: str) -> Callable[[IngestionJob], None]:
    """on_complete for a feed save: saved only when the job succeeded.

    Both updates are keyed on the claim token, so a late callback from a
    superseded claim changes nothing.
    """
    vault_path = settings.vault_path

    def on_complete(job: IngestionJob) -> None:
        def write(store: FeedStore) -> None:
            if job.status == JobStatus.COMPLETE:
                store.complete_save(url, token, _vault_relative(vault_path, job.result_path))
            else:
                store.fail_save(url, token, job.error or "save failed (no error message)")

        # A lost write leaves the claim pending although the page exists, and a Retry
        # after the stale window would re-run (and re-pay for) the pipeline. Ride out a
        # write lock held by the daily sync before giving up.
        for attempt in range(_CALLBACK_ATTEMPTS):
            try:
                _with_store(settings, write)
                return
            except sqlite3.OperationalError as exc:
                transient = "locked" in str(exc) or "busy" in str(exc)
                if not transient or attempt == _CALLBACK_ATTEMPTS - 1:
                    raise
                _sleep(_CALLBACK_BACKOFF_S * 2**attempt)

    return on_complete


@router.post(
    "/feed/{item_id}/save",
    response_model=WikiIngestResponse,
    dependencies=[Depends(reject_cross_site)],
)
async def save_to_vault(
    item_id: int, settings: Annotated[Settings, Depends(get_settings)]
) -> WikiIngestResponse:
    """Send a feed item through KLIB-1 once (spec 006 Decision 4).

    Claims the url first, so a double tap or a saved page never re-runs (and
    re-pays for) the pipeline. Poll GET /wiki/ingest/{job_id} for progress.
    """
    _require_enabled(settings)
    row = await _store_write(settings, lambda s: s.get_item(item_id))
    if row is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    url = str(row["url"])
    try:
        detect_content_type(url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    page_exists = _page_exists(settings.vault_path, row["wiki_path"])
    now_iso = datetime.now(UTC).isoformat()
    claim = await _store_write(settings, lambda s: s.claim_save(url, now_iso, page_exists))
    if not claim.ok or claim.token is None:
        detail = (
            f"already saved to {claim.wiki_path}"
            if claim.reason == "saved"
            else "save already in progress"
        )
        raise HTTPException(status_code=409, detail=detail)
    token = claim.token

    try:
        # On the event loop: start_ingestion_job uses asyncio.create_task.
        job_id = wiki.start_ingestion_job(url, on_complete=_save_callback(settings, url, token))
    except Exception as exc:
        logger.exception("Feed save could not start for %s", url)
        try:
            await asyncio.to_thread(_with_store, settings, lambda s: s.release_save(url, token))
        except sqlite3.Error:
            # Keep the start error: it's the actionable one. The claim goes stale in 15 min.
            logger.exception("Feed save claim not released for %s", url)
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        raise HTTPException(status_code=500, detail=detail) from exc

    try:
        await asyncio.to_thread(
            _with_store, settings, lambda s: s.record_signal(item_id, "save", "save")
        )
    except sqlite3.Error:
        # The job is running and feed_saves is the authoritative record.
        logger.exception("Feed save signal not recorded for %s", url)

    return WikiIngestResponse(job_id=job_id, status="fetching", message="Saving to vault")
