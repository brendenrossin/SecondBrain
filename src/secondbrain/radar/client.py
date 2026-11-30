"""Read-only client for Radar's local /v1 API (spec 010, Design §1 and §4).

Every method returns a ``RadarResult`` and never raises. The state comes from one mapping, which
checks the status code before the body:

1. disabled → ``disabled`` (no request is made)
2. any ``httpx.RequestError`` → ``unavailable``
3. 5xx → ``unavailable``
4. 1xx / 3xx (redirects aren't followed) → ``incompatible``
5. 404 on ``/v1/tools/{slug}`` → ``ok`` with ``data=None``
6. 400 on ``/v1/tools`` when a cursor was sent → ``bad_cursor``
7. any other 4xx → ``incompatible``
8. 2xx that isn't JSON → ``unavailable``
9. 2xx JSON that fails the model → ``incompatible``
10. health with ``schema_version`` below the minimum → ``incompatible``

Data methods don't call ``health()``; the orchestrators call it once and stop unless it's ok.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from secondbrain.config import Settings
from secondbrain.radar.models import (
    RADAR_MIN_SCHEMA_VERSION,
    Kind,
    Level,
    MyCall,
    RadarChanges,
    RadarHealth,
    RadarResult,
    RadarSort,
    RadarToolDetail,
    RadarToolPage,
    RadarToolSummary,
)

logger = logging.getLogger(__name__)

PAGE_LIMIT = 50
PAGE_TIMEOUT = httpx.Timeout(3.0, connect=1.0)
BRIEF_TIMEOUT = httpx.Timeout(1.5)

_newer_schema_logged = False


def reset_schema_log() -> None:
    """Forget that a newer schema_version was logged (tests only)."""
    global _newer_schema_logged
    _newer_schema_logged = False


def format_since(when: datetime) -> str:
    """``when`` in UTC, whole seconds, as Radar's ``since`` parameter expects."""
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class RadarClient:
    """Thin sync wrapper over ``httpx.Client`` for Radar's GET-only /v1 routes."""

    def __init__(
        self,
        origin: str,
        *,
        enabled: bool,
        timeout: httpx.Timeout,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.origin = origin
        self.enabled = enabled
        self._http = httpx.Client(
            base_url=origin,
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            headers={"Host": "127.0.0.1"},
        )

    @classmethod
    def for_page(
        cls,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
        *,
        enabled: bool | None = None,
    ) -> RadarClient:
        """The page preset: 3 s read, 1 s connect."""
        return cls._preset(settings, PAGE_TIMEOUT, transport, enabled)

    @classmethod
    def for_brief(
        cls,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
        *,
        enabled: bool | None = None,
    ) -> RadarClient:
        """The briefing preset: 1.5 s per httpx phase.

        That bounds a *hung* Radar to about 1.5 s per request (two requests per brief). A server
        trickling bytes can take longer, because httpx's read timeout restarts on every chunk.
        """
        return cls._preset(settings, BRIEF_TIMEOUT, transport, enabled)

    @classmethod
    def _preset(
        cls,
        settings: Settings,
        timeout: httpx.Timeout,
        transport: httpx.BaseTransport | None,
        enabled: bool | None,
    ) -> RadarClient:
        return cls(
            settings.radar_origin,
            enabled=settings.radar_enabled if enabled is None else enabled,
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # --- public, never raise -----------------------------------------------------------------

    def health(self) -> RadarResult[RadarHealth]:
        result = self._request("/v1/health", RadarHealth)
        if result.state != "ok" or result.data is None:
            return result
        version = result.data.schema_version
        if version < RADAR_MIN_SCHEMA_VERSION:
            return RadarResult("incompatible", detail=f"schema_version {version}")
        if version > RADAR_MIN_SCHEMA_VERSION:
            self._log_newer_schema(version)
        return result

    def list_tools(
        self,
        *,
        maturity: Level | None = None,
        status: MyCall | None = None,
        kind: Kind | None = None,
        q: str | None = None,
        cursor: str | None = None,
        sort: RadarSort | None = None,
    ) -> RadarResult[RadarToolPage]:
        params: dict[str, Any] = {"limit": PAGE_LIMIT}
        for key, value in (
            ("maturity", maturity),
            ("status", status),
            ("kind", kind),
            ("q", q),
            ("cursor", cursor),
            ("sort", sort),
        ):
            if value is not None:
                params[key] = value
        return self._request(
            "/v1/tools", RadarToolPage, params=params, cursor_sent=cursor is not None
        )

    def set_call(self, slug: str, status: MyCall, note: str = "") -> RadarResult[RadarToolSummary]:
        """POST my call to Radar (its spec 004). Server-side only: no Origin or Sec-Fetch-* header."""
        return self._request(
            f"/v1/tools/{quote(slug, safe='')}/call",
            RadarToolSummary,
            slug=slug,
            method="POST",
            payload={"status": status, "note": note},
        )

    def tool(self, slug: str) -> RadarResult[RadarToolDetail]:
        return self._request(f"/v1/tools/{quote(slug, safe='')}", RadarToolDetail, slug=slug)

    def changes_since(self, since: datetime) -> RadarResult[RadarChanges]:
        return self._request("/v1/changes", RadarChanges, params={"since": format_since(since)})

    # --- the mapping -------------------------------------------------------------------------

    def _request[M: BaseModel](
        self,
        path: str,
        model: type[M],
        *,
        params: dict[str, Any] | None = None,
        cursor_sent: bool = False,
        slug: str | None = None,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
    ) -> RadarResult[M]:
        if not self.enabled:
            return RadarResult("disabled")
        try:
            response = self._http.request(method, path, params=params, json=payload)
        except httpx.RequestError as exc:
            return RadarResult("unavailable", detail=f"{type(exc).__name__} at {self.origin}")

        status = response.status_code
        http_detail = f"HTTP {status} from {path}"
        if status >= 500:
            return RadarResult("unavailable", detail=http_detail)
        if status < 200 or 300 <= status < 400:
            return RadarResult("incompatible", detail=http_detail)
        if status >= 400:
            # Radar's own "no tool" JSON means an unknown slug. A bare 404 (e.g. an older Radar without
            # the route, such as /call before Radar spec 004) is an incompatible API, not a missing tool.
            if status == 404 and slug is not None and _error_text(response).startswith("no tool"):
                return RadarResult("ok", detail=f"no radar tool {slug!r}")
            if status == 400 and cursor_sent:
                return RadarResult("bad_cursor", detail=_error_text(response))
            return RadarResult("incompatible", detail=http_detail)

        try:
            body = json.loads(response.content)
        except (ValueError, httpx.DecodingError):  # empty, not JSON, not UTF-8, bad encoding
            return RadarResult("unavailable", detail=f"non-JSON body from {path}")
        try:
            return RadarResult("ok", data=model.model_validate(body))
        except ValidationError as exc:
            first = exc.errors()[0]
            loc = ".".join(str(part) for part in first["loc"])
            return RadarResult("incompatible", detail=f"{path}: {loc} {first['msg']}")

    @staticmethod
    def _log_newer_schema(version: int) -> None:
        global _newer_schema_logged
        if not _newer_schema_logged:
            _newer_schema_logged = True
            logger.info(
                "Radar reports schema_version %d (>= %d): additive, still compatible",
                version,
                RADAR_MIN_SCHEMA_VERSION,
            )


def _error_text(response: httpx.Response) -> str:
    """Radar's JSON ``error`` message, or the raw text when the body isn't that shape."""
    try:
        body = json.loads(response.content)
    except (ValueError, httpx.DecodingError):
        return "unreadable error body"
    if isinstance(body, dict) and isinstance(body.get("error"), str):
        return str(body["error"])
    return response.text[:200]
