"""Tests for the feed API endpoints — flag gating, response shape, click recording."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from secondbrain.api import feed as feed_api
from secondbrain.api.dependencies import get_settings
from secondbrain.feed.models import FeedItem
from secondbrain.ingestion.pipeline import IngestionJob, JobStatus
from secondbrain.stores.feed import FeedStore
from tests.conftest import override_vault_path


@contextmanager
def override_feed_settings(*, enabled, data_path):
    """Temporarily point the cached settings at a throwaway feed db."""
    settings = get_settings()
    original = (settings.feed_enabled, settings.data_path)
    settings.feed_enabled = enabled
    settings.data_path = data_path
    try:
        yield settings
    finally:
        settings.feed_enabled, settings.data_path = original


def _seed(data_path, db_name, items):
    store = FeedStore(data_path / db_name)
    try:
        store.add_items(items)
        store.update_summaries([i for i in items if i.summary])
    finally:
        store.close()


def _item(url, title, type="ai", score=1.0, summary=None):
    return FeedItem(
        url=url,
        source_label="Src",
        type=type,
        title=title,
        snippet="body",
        score=score,
        summary=summary,
    )


@pytest.fixture
def seeded(tmp_path):
    """A feed db with one summarized AI item and one unsummarized sports item."""
    settings = get_settings()
    _seed(
        tmp_path,
        settings.feed_db_name,
        [
            _item("https://x/ai", "Agents ship", score=9.0, summary="hot take"),
            _item("https://x/nfl", "Padres win", type="sports", score=1.0),
        ],
    )
    return tmp_path


class TestFeedFlagGating:
    def test_disabled_returns_empty_feed(self, client, seeded):
        with override_feed_settings(enabled=False, data_path=seeded):
            body = client.get("/api/v1/feed").json()
        assert body == {"generated": False, "sections": [], "items": []}

    def test_disabled_does_not_touch_the_store(self, client, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "secondbrain.api.feed._fetch_recent",
            lambda _s: pytest.fail("store must not be read when feed_enabled=False"),
        )
        with override_feed_settings(enabled=False, data_path=tmp_path):
            assert client.get("/api/v1/feed").status_code == 200


class TestFeedShape:
    def test_returns_items_ranked_by_score(self, client, seeded):
        with override_feed_settings(enabled=True, data_path=seeded):
            body = client.get("/api/v1/feed").json()
        assert [i["title"] for i in body["items"]] == ["Agents ship", "Padres win"]
        assert body["items"][0]["snippet"] == "body"

    def test_sections_contain_only_summarized_items(self, client, seeded):
        with override_feed_settings(enabled=True, data_path=seeded):
            body = client.get("/api/v1/feed").json()
        assert body["generated"] is True
        assert [s["heading"] for s in body["sections"]] == ["AI"]
        assert body["sections"][0]["items"] == [
            {"url": "https://x/ai", "title": "Agents ship", "take": "hot take"}
        ]

    def test_generated_false_when_nothing_was_summarized(self, client, tmp_path):
        settings = get_settings()
        _seed(tmp_path, settings.feed_db_name, [_item("https://x/raw", "Unsummarized")])
        with override_feed_settings(enabled=True, data_path=tmp_path):
            body = client.get("/api/v1/feed").json()
        assert body["generated"] is False
        assert body["sections"] == []
        assert len(body["items"]) == 1

    def test_empty_store_returns_empty_lists(self, client, tmp_path):
        with override_feed_settings(enabled=True, data_path=tmp_path):
            body = client.get("/api/v1/feed").json()
        assert body == {"generated": False, "sections": [], "items": []}


class TestFeedClick:
    def test_click_returns_url_and_records_it(self, client, seeded):
        settings = get_settings()
        with override_feed_settings(enabled=True, data_path=seeded):
            item_id = client.get("/api/v1/feed").json()["items"][0]["id"]
            resp = client.post(f"/api/v1/feed/{item_id}/click")
            assert resp.status_code == 200
            assert resp.json() == {"url": "https://x/ai"}

        store = FeedStore(seeded / settings.feed_db_name)
        try:
            row = next(r for r in store.get_recent() if r["id"] == item_id)
        finally:
            store.close()
        assert row["clicked_at"] is not None

    def test_unknown_item_returns_404(self, client, seeded):
        with override_feed_settings(enabled=True, data_path=seeded):
            resp = client.post("/api/v1/feed/99999/click")
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()


def _seed_overviews(data_path, overviews):
    store = FeedStore(data_path / get_settings().feed_db_name)
    try:
        store.replace_section_overviews(overviews)
    finally:
        store.close()


class TestSectionOverviews:
    def test_overview_is_returned_on_the_matching_section(self, client, seeded):
        _seed_overviews(seeded, {"ai": "Agents everywhere today."})
        with override_feed_settings(enabled=True, data_path=seeded):
            body = client.get("/api/v1/feed").json()
        assert body["sections"][0]["overview"] == "Agents everywhere today."

    def test_overview_is_null_when_none_was_stored(self, client, seeded):
        with override_feed_settings(enabled=True, data_path=seeded):
            body = client.get("/api/v1/feed").json()
        assert body["sections"][0]["overview"] is None

    def test_blank_overview_is_normalized_to_null(self, client, seeded):
        _seed_overviews(seeded, {"ai": ""})
        with override_feed_settings(enabled=True, data_path=seeded):
            body = client.get("/api/v1/feed").json()
        assert body["sections"][0]["overview"] is None

    def test_overview_for_a_type_with_no_summarized_items_creates_no_section(self, client, seeded):
        # The sports item in `seeded` is unsummarized, so it earns no section.
        _seed_overviews(seeded, {"sports": "Orphaned sports overview."})
        with override_feed_settings(enabled=True, data_path=seeded):
            body = client.get("/api/v1/feed").json()
        assert [s["heading"] for s in body["sections"]] == ["AI"]
        assert body["sections"][0]["overview"] is None


# --- Spec 006 ---------------------------------------------------------------------------

WHY = {
    "trust": 0.8,
    "keywords": [{"keyword": "agents", "weight": 2.0}],
    "recency": 0.5,
    "score": 1.2,
}


def _ranked(url, title="T", source="Src", why=None, summary="take"):
    it = _item(url, title, summary=summary)
    it.source_label = source
    it.rank_why = WHY if why is None else why
    return it


@contextmanager
def _open(data_path):
    store = FeedStore(data_path / get_settings().feed_db_name)
    try:
        yield store
    finally:
        store.close()


def _feed(client):
    resp = client.get("/api/v1/feed")
    assert resp.status_code == 200
    return {i["url"]: i for i in resp.json()["items"]}


class TestFeedReadFields:
    def test_get_feed_returns_vote_save_state_and_why(self, client, tmp_path):
        _seed(tmp_path, get_settings().feed_db_name, [_ranked("https://x/a")])
        with _open(tmp_path) as store:
            store.set_vote(store.get_recent()[0]["id"], "up")
        with override_feed_settings(enabled=True, data_path=tmp_path):
            item = _feed(client)["https://x/a"]
        assert item["vote"] == "up"
        assert item["save_state"] == "none"
        assert item["wiki_path"] is None
        assert item["save_error"] is None
        assert set(item["why"]) == {"trust", "keywords", "recency", "score"}
        assert item["why"]["keywords"] == [{"keyword": "agents", "weight": 2.0}]

    def test_malformed_or_missing_rank_why_never_breaks_the_feed(self, client, tmp_path):
        _seed(
            tmp_path,
            get_settings().feed_db_name,
            [_item("https://x/bad", "Bad"), _item("https://x/null", "Null")],
        )
        with _open(tmp_path) as store:
            store.conn.execute(
                "UPDATE feed_items SET rank_why = '{not json' WHERE url = 'https://x/bad'"
            )
            store.conn.commit()
        with override_feed_settings(enabled=True, data_path=tmp_path):
            items = _feed(client)
        assert items["https://x/bad"]["why"] is None
        assert items["https://x/null"]["why"] is None

    def test_a_why_with_the_wrong_shape_is_null(self, client, tmp_path):
        _seed(tmp_path, get_settings().feed_db_name, [_ranked("https://x/a", why={"trust": "hi"})])
        with override_feed_settings(enabled=True, data_path=tmp_path):
            assert _feed(client)["https://x/a"]["why"] is None


class FaultyConn:
    """A real connection that raises OperationalError on statements containing `needle`."""

    def __init__(self, real, needle):
        self._real = real
        self._needle = needle

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __enter__(self):
        return self._real.__enter__()

    def __exit__(self, *exc):
        return self._real.__exit__(*exc)

    def execute(self, sql, params=()):
        if self._needle in sql:
            raise sqlite3.OperationalError("disk I/O error")
        return self._real.execute(sql, params)


def _faulty_store(monkeypatch, needle):
    """Make the API open real FeedStores whose connection faults on `needle`."""
    real_store = feed_api._store

    def store(settings):
        s = real_store(settings)
        s._conn = FaultyConn(s.conn, needle)
        return s

    monkeypatch.setattr(feed_api, "_store", store)


def _signal_rows(data_path):
    with _open(data_path) as store:
        rows = store.conn.execute("SELECT * FROM feed_signals ORDER BY id").fetchall()
        return [dict(r) for r in rows]


@pytest.fixture
def ranked(tmp_path):
    """One ranked, summarized item from "Simon Willison" matching agents + Claude."""
    why = {
        **WHY,
        "keywords": [{"keyword": "agents", "weight": 2.0}, {"keyword": "Claude", "weight": 1.8}],
    }
    _seed(
        tmp_path,
        get_settings().feed_db_name,
        [_ranked("https://x/a", source="Simon Willison", why=why)],
    )
    with _open(tmp_path) as store:
        item_id = store.get_recent()[0]["id"]
    with override_feed_settings(enabled=True, data_path=tmp_path):
        yield tmp_path, item_id


class TestVoteEndpoint:
    def test_upvote_records_a_thumb_with_the_snapshot(self, client, ranked):
        data, item_id = ranked
        resp = client.post(f"/api/v1/feed/{item_id}/vote", json={"vote": "up"})
        assert resp.status_code == 200
        assert resp.json() == {"vote": "up"}
        rows = _signal_rows(data)
        assert len(rows) == 1
        assert (rows[0]["channel"], rows[0]["value"], rows[0]["source_label"]) == (
            "thumb",
            "up",
            "Simon Willison",
        )
        assert json.loads(rows[0]["keywords"]) == ["agents", "Claude"]

    def test_clearing_a_vote_returns_null_and_is_idempotent(self, client, ranked):
        data, item_id = ranked
        client.post(f"/api/v1/feed/{item_id}/vote", json={"vote": "up"})
        for _ in range(2):
            resp = client.post(f"/api/v1/feed/{item_id}/vote", json={"vote": "none"})
            assert resp.status_code == 200
            assert resp.json() == {"vote": None}
        assert _signal_rows(data) == []

    def test_voting_on_an_unknown_item_fails_without_writing(self, client, ranked):
        data, _ = ranked
        resp = client.post("/api/v1/feed/999999/vote", json={"vote": "up"})
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Feed item not found"
        assert _signal_rows(data) == []

    def test_an_invalid_vote_value_is_rejected(self, client, ranked):
        data, item_id = ranked
        resp = client.post(f"/api/v1/feed/{item_id}/vote", json={"vote": "love"})
        assert resp.status_code == 422
        assert _signal_rows(data) == []

    def test_a_database_failure_on_vote_is_a_500(self, client, ranked, monkeypatch):
        data, item_id = ranked
        _faulty_store(monkeypatch, "INSERT INTO feed_signals")
        resp = client.post(f"/api/v1/feed/{item_id}/vote", json={"vote": "up"})
        assert resp.status_code == 500
        monkeypatch.undo()
        assert _signal_rows(data) == []


class TestClickEndpoint:
    def test_only_the_first_click_is_a_signal(self, client, ranked):
        data, item_id = ranked
        for _ in range(2):
            assert client.post(f"/api/v1/feed/{item_id}/click").status_code == 200
        rows = _signal_rows(data)
        assert [(r["channel"], r["value"]) for r in rows] == [("click", "click")]
        assert rows[0]["source_label"] == "Simon Willison"

    def test_a_beacon_shaped_click_is_accepted(self, client, ranked):
        data, item_id = ranked
        resp = client.post(
            f"/api/v1/feed/{item_id}/click", content=b"", headers={"Content-Type": "text/plain"}
        )
        assert resp.status_code == 200
        assert resp.json() == {"url": "https://x/a"}
        assert [r["channel"] for r in _signal_rows(data)] == ["click"]

    def test_a_click_is_atomic(self, client, ranked, monkeypatch):
        data, item_id = ranked
        _faulty_store(monkeypatch, "INSERT INTO feed_signals")
        assert client.post(f"/api/v1/feed/{item_id}/click").status_code == 500
        monkeypatch.undo()
        with _open(data) as store:
            assert store.get_item(item_id)["clicked_at"] is None
        assert _signal_rows(data) == []

    def test_clicking_an_unknown_item_fails_without_writing(self, client, ranked):
        data, _ = ranked
        resp = client.post("/api/v1/feed/999999/click")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Feed item not found"
        assert _signal_rows(data) == []


class TestFeedDisabled:
    @pytest.mark.parametrize(
        ("path", "body"),
        [("vote", {"vote": "up"}), ("click", None), ("save", None)],
    )
    def test_the_feed_endpoints_refuse_when_the_feed_is_disabled(self, client, ranked, path, body):
        data, item_id = ranked
        with override_feed_settings(enabled=False, data_path=data):
            resp = client.post(f"/api/v1/feed/{item_id}/{path}", json=body)
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Feed item not found"


def test_vote_click_save_never_load_feed_config(client, ranked, monkeypatch):
    _, item_id = ranked

    def forbidden(*_a, **_k):
        pytest.fail("load_feed_config must not be called on vote, click or save")

    monkeypatch.setattr("secondbrain.feed.config.load_feed_config", forbidden)
    monkeypatch.setattr("secondbrain.feed.pipeline.load_feed_config", forbidden)
    with override_vault_path(None):
        assert client.post(f"/api/v1/feed/{item_id}/vote", json={"vote": "up"}).status_code == 200
        assert client.post(f"/api/v1/feed/{item_id}/click").status_code == 200
        assert client.post(f"/api/v1/feed/{item_id}/vote", json={"vote": "none"}).status_code == 200


# --- Save to vault --------------------------------------------------------------------


@pytest.fixture
def vault(tmp_path):
    path = tmp_path / "vault"
    (path / "Wiki").mkdir(parents=True)
    with override_vault_path(path):
        yield path


@pytest.fixture
def saveable(tmp_path, vault):  # noqa: ARG001 — vault sets vault_path for the test
    """A summarized "Import AI" item matching ["eval"], with an https url and no save."""
    data = tmp_path / "data"
    why = {**WHY, "keywords": [{"keyword": "eval", "weight": 1.0}]}
    _seed(data, get_settings().feed_db_name, [_ranked("https://x/a", source="Import AI", why=why)])
    with _open(data) as store:
        item_id = store.get_recent()[0]["id"]
    with override_feed_settings(enabled=True, data_path=data):
        yield data, item_id


@pytest.fixture
def start_job(monkeypatch):
    jobs = iter(f"job{i}" for i in range(1, 100))
    mock = MagicMock(side_effect=lambda *_a, **_k: next(jobs))
    monkeypatch.setattr("secondbrain.api.wiki.start_ingestion_job", mock)
    return mock


def _save(client, item_id):
    return client.post(f"/api/v1/feed/{item_id}/save")


def _saves(data):
    with _open(data) as store:
        return [dict(r) for r in store.conn.execute("SELECT * FROM feed_saves").fetchall()]


def _finish(start_job, call_index, **job_fields):
    """Run the real on_complete the endpoint handed to start_ingestion_job."""
    call = start_job.call_args_list[call_index]
    job = IngestionJob(job_id="j", url=call.args[0], **job_fields)
    call.kwargs["on_complete"](job)


def _seed_save(data, url, requested_at, completed_at=None, wiki_path=None, error=None):
    with _open(data) as store:
        store.conn.execute(
            "INSERT INTO feed_saves VALUES (?, ?, ?, ?, ?)",
            (url, requested_at, completed_at, wiki_path, error),
        )
        store.conn.commit()


def _ago(**kw):
    return (datetime.now(UTC) - timedelta(**kw)).isoformat()


class TestSaveEndpoint:
    def test_saving_starts_one_job_and_records_intent_with_the_snapshot(
        self, client, saveable, start_job
    ):
        data, item_id = saveable
        resp = _save(client, item_id)
        assert resp.status_code == 200
        body = resp.json()
        assert (body["job_id"], body["status"]) == ("job1", "fetching")
        start_job.assert_called_once()
        assert start_job.call_args.args == ("https://x/a",)
        assert callable(start_job.call_args.kwargs["on_complete"])
        save = next(r for r in _signal_rows(data) if r["channel"] == "save")
        assert save["source_label"] == "Import AI"
        assert json.loads(save["keywords"]) == ["eval"]
        assert _feed(client)["https://x/a"]["save_state"] == "pending"

    def test_saved_only_when_the_job_completes_with_a_vault_relative_path(
        self, client, saveable, start_job, vault
    ):
        _, item_id = saveable
        _save(client, item_id)
        _finish(start_job, 0, status=JobStatus.COMPLETE, result_path=str(vault / "Wiki" / "x.md"))
        item = _feed(client)["https://x/a"]
        assert (item["save_state"], item["wiki_path"], item["save_error"]) == (
            "saved",
            "Wiki/x.md",
            None,
        )

    def test_a_result_outside_the_vault_falls_back_to_the_file_name(
        self, client, saveable, start_job
    ):
        _, item_id = saveable
        _save(client, item_id)
        _finish(start_job, 0, status=JobStatus.COMPLETE, result_path="/elsewhere/Wiki/y.md")
        assert _feed(client)["https://x/a"]["wiki_path"] == "y.md"

    def test_a_failed_job_is_reported_and_can_be_retried_once(self, client, saveable, start_job):
        data, item_id = saveable
        _save(client, item_id)
        _finish(start_job, 0, status=JobStatus.FAILED, error="Content blocked by safety audit: x")
        item = _feed(client)["https://x/a"]
        assert (item["save_state"], item["save_error"]) == (
            "failed",
            "Content blocked by safety audit: x",
        )
        assert any(r["channel"] == "save" for r in _signal_rows(data))

        assert _save(client, item_id).status_code == 200
        item = _feed(client)["https://x/a"]
        assert (item["save_state"], item["save_error"]) == ("pending", None)

        third = _save(client, item_id)
        assert third.status_code == 409
        assert third.json()["detail"] == "save already in progress"
        assert start_job.call_count == 2

    def test_a_second_save_of_a_saved_item_never_reruns_klib1(
        self, client, saveable, start_job, vault
    ):
        data, item_id = saveable
        (vault / "Wiki" / "x.md").write_text("page")
        _seed_save(data, "https://x/a", _ago(days=1), _ago(hours=1), "Wiki/x.md")
        resp = _save(client, item_id)
        assert resp.status_code == 409
        assert resp.json()["detail"] == "already saved to Wiki/x.md"
        start_job.assert_not_called()

    def test_a_page_deleted_from_the_vault_can_be_saved_again(self, client, saveable, start_job):
        data, item_id = saveable
        _seed_save(data, "https://x/a", _ago(days=1), _ago(hours=1), "Wiki/x.md")
        assert _save(client, item_id).status_code == 200
        start_job.assert_called_once()

    def test_a_double_tap_starts_one_job(self, client, saveable, start_job):
        _, item_id = saveable
        assert _save(client, item_id).status_code == 200
        second = _save(client, item_id)
        assert second.status_code == 409
        assert second.json()["detail"] == "save already in progress"
        assert start_job.call_count == 1

    @pytest.mark.parametrize(
        ("age", "state", "starts"),
        [
            (timedelta(minutes=14, seconds=59), "pending", False),
            (timedelta(minutes=15), "failed", True),
            (timedelta(minutes=16), "failed", True),
        ],
    )
    def test_a_stale_pending_claim_becomes_retryable_at_15_minutes(
        self, client, saveable, start_job, age, state, starts
    ):
        data, item_id = saveable
        _seed_save(data, "https://x/a", (datetime.now(UTC) - age).isoformat())
        assert _feed(client)["https://x/a"]["save_state"] == state
        resp = _save(client, item_id)
        if starts:
            assert resp.status_code == 200
            start_job.assert_called_once()
        else:
            assert resp.status_code == 409
            assert resp.json()["detail"] == "save already in progress"
            start_job.assert_not_called()

    def test_saving_an_unknown_item_fails(self, client, saveable, start_job):
        data, _ = saveable
        resp = _save(client, 999999)
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Feed item not found"
        start_job.assert_not_called()
        assert _signal_rows(data) == []
        assert _saves(data) == []

    @pytest.mark.usefixtures("vault")
    def test_a_url_the_ingestion_pipeline_rejects_is_surfaced(self, client, tmp_path, start_job):
        data = tmp_path / "data"
        _seed(data, get_settings().feed_db_name, [_ranked("ftp://x/a")])
        with _open(data) as store:
            item_id = store.get_recent()[0]["id"]
        with override_feed_settings(enabled=True, data_path=data):
            resp = _save(client, item_id)
        assert resp.status_code == 422
        assert resp.json()["detail"] == "Only HTTP/HTTPS URLs are supported, got scheme: 'ftp'"
        start_job.assert_not_called()
        assert _signal_rows(data) == []
        assert _saves(data) == []

    @pytest.mark.parametrize(
        ("missing", "detail"),
        [
            ("vault_path", "SECONDBRAIN_VAULT_PATH not configured"),
            ("anthropic_api_key", "Safety auditor requires SECONDBRAIN_ANTHROPIC_API_KEY"),
        ],
    )
    def test_a_job_that_cannot_start_releases_its_claim(
        self, client, saveable, monkeypatch, missing, detail
    ):
        data, item_id = saveable
        monkeypatch.setattr(get_settings(), missing, None)
        resp = _save(client, item_id)
        assert resp.status_code == 500
        assert resp.json()["detail"] == detail
        assert _saves(data) == []
        assert not any(r["channel"] == "save" for r in _signal_rows(data))

    @pytest.mark.usefixtures("start_job")
    def test_a_save_signal_failure_after_the_job_started_still_succeeds(
        self, client, saveable, monkeypatch, caplog
    ):
        data, item_id = saveable

        def boom(*_a, **_k):
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(FeedStore, "record_signal", boom)
        with caplog.at_level("ERROR", logger="secondbrain.api.feed"):
            resp = _save(client, item_id)
        assert resp.status_code == 200
        assert resp.json()["job_id"] == "job1"
        assert any("save signal" in r.getMessage() for r in caplog.records)
        saves = _saves(data)
        assert len(saves) == 1
        assert (saves[0]["completed_at"], saves[0]["error"]) == (None, None)

    def test_votes_and_saved_state_survive_the_item_prune(self, client, saveable):
        data, item_id = saveable
        client.post(f"/api/v1/feed/{item_id}/vote", json={"vote": "up"})
        _seed_save(data, "https://x/a", _ago(days=31), _ago(days=31), "Wiki/x.md")
        with _open(data) as store:
            store.conn.execute("UPDATE feed_items SET fetched_at = ?", (_ago(days=31),))
            store.conn.commit()
            assert store.prune_old(30) == 1
            store.add_items([_ranked("https://x/a")])
        item = _feed(client)["https://x/a"]
        assert (item["vote"], item["save_state"]) == ("up", "saved")


class TestReviewFixes:
    """tri-review fixes on the save/click/vote endpoints."""

    @pytest.mark.parametrize("site", ["cross-site", "same-site"])
    @pytest.mark.parametrize("action", ["save", "click", "vote"])
    def test_cross_site_browser_requests_are_refused(
        self, client, saveable, start_job, site, action
    ):
        data, item_id = saveable
        kwargs = {"json": {"vote": "up"}} if action == "vote" else {}
        resp = client.post(
            f"/api/v1/feed/{item_id}/{action}", headers={"Sec-Fetch-Site": site}, **kwargs
        )
        assert resp.status_code == 403
        assert resp.json()["detail"] == "cross-site request refused"
        start_job.assert_not_called()
        assert _signal_rows(data) == []
        assert _saves(data) == []

    @pytest.mark.parametrize("site", ["same-origin", "none"])
    def test_same_origin_requests_pass(self, client, saveable, start_job, site):
        _, item_id = saveable
        resp = client.post(f"/api/v1/feed/{item_id}/save", headers={"Sec-Fetch-Site": site})
        assert resp.status_code == 200
        start_job.assert_called_once()

    def test_a_failed_release_keeps_the_start_error(self, client, saveable, monkeypatch, caplog):
        _, item_id = saveable
        monkeypatch.setattr(get_settings(), "vault_path", None)

        def boom(*_a, **_k):
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(FeedStore, "release_save", boom)
        with caplog.at_level("ERROR", logger="secondbrain.api.feed"):
            resp = _save(client, item_id)
        assert resp.status_code == 500
        assert resp.json()["detail"] == "SECONDBRAIN_VAULT_PATH not configured"
        assert any("claim not released" in r.getMessage() for r in caplog.records)

    def test_a_failed_job_without_a_message_stores_a_default_error(
        self, client, saveable, start_job
    ):
        data, item_id = saveable
        assert _save(client, item_id).status_code == 200
        _finish(start_job, 0, status=JobStatus.FAILED, error="")
        assert _saves(data)[0]["error"] == "save failed (no error message)"


class TestCodeReviewFixes:
    """witt-verify code review fixes (specs 006/009)."""

    @pytest.mark.parametrize(
        "origin",
        ["https://evil.example", "null", "http://100.64.1.2:7860", "http://localhost:3000"],
    )
    def test_a_foreign_origin_without_sec_fetch_site_is_refused(
        self, client, saveable, start_job, origin
    ):
        _, item_id = saveable
        resp = client.post(f"/api/v1/feed/{item_id}/save", headers={"Origin": origin})
        assert resp.status_code == 403
        start_job.assert_not_called()

    @pytest.mark.parametrize("origin", ["http://localhost:7860", "HTTP://127.0.0.1:7860"])
    def test_a_loopback_origin_without_sec_fetch_site_passes(
        self, client, saveable, start_job, origin
    ):
        _, item_id = saveable
        resp = client.post(f"/api/v1/feed/{item_id}/save", headers={"Origin": origin})
        assert resp.status_code == 200
        start_job.assert_called_once()

    def test_a_foreign_host_header_is_refused(self, client):
        resp = client.get("/health", headers={"Host": "rebound.attacker.example"})
        assert resp.status_code == 400

    @pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000"])
    def test_loopback_host_headers_pass(self, client, host):
        assert client.get("/health", headers={"Host": host}).status_code == 200

    def test_the_save_callback_rides_out_a_locked_db(
        self, client, saveable, start_job, monkeypatch
    ):
        data, item_id = saveable
        assert _save(client, item_id).status_code == 200
        real = FeedStore.complete_save
        failures = iter([True, True, False])

        def flaky(self, *args, **kwargs):
            if next(failures):
                raise sqlite3.OperationalError("database is locked")
            return real(self, *args, **kwargs)

        sleeps: list[float] = []
        monkeypatch.setattr(FeedStore, "complete_save", flaky)
        monkeypatch.setattr(feed_api, "_sleep", sleeps.append)
        result = str(get_settings().vault_path / "Wiki" / "x.md")
        _finish(start_job, 0, status=JobStatus.COMPLETE, result_path=result)
        assert _saves(data)[0]["wiki_path"] == "Wiki/x.md"
        assert sleeps == [1.0, 2.0]

    def test_the_save_callback_gives_up_after_its_attempts(
        self, client, saveable, start_job, monkeypatch
    ):
        _, item_id = saveable
        assert _save(client, item_id).status_code == 200

        def locked(*_a, **_k):
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(FeedStore, "complete_save", locked)
        monkeypatch.setattr(feed_api, "_sleep", lambda _s: None)
        with pytest.raises(sqlite3.OperationalError):
            _finish(start_job, 0, status=JobStatus.COMPLETE, result_path="/x/Wiki/x.md")


def test_a_non_transient_callback_error_is_not_retried(client, saveable, start_job, monkeypatch):
    _, item_id = saveable
    assert _save(client, item_id).status_code == 200
    calls: list[int] = []

    def broken(*_a, **_k):
        calls.append(1)
        raise sqlite3.OperationalError("no such table: feed_saves")

    monkeypatch.setattr(FeedStore, "complete_save", broken)
    monkeypatch.setattr(feed_api, "_sleep", lambda _s: pytest.fail("must not back off"))
    with pytest.raises(sqlite3.OperationalError):
        _finish(start_job, 0, status=JobStatus.COMPLETE, result_path="/x/Wiki/x.md")
    assert len(calls) == 1
