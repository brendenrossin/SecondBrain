import json
import sqlite3
import tempfile
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from secondbrain.feed.models import FeedItem
from secondbrain.stores.feed import FeedStore, SaveClaim


def _item(url, title="t", type="ai", score=1.0, summary=None):
    return FeedItem(
        url=url,
        source_label="s",
        type=type,
        title=title,
        snippet="snip",
        score=score,
        summary=summary,
    )


def _store(tmp_path):
    return FeedStore(tmp_path / "feed.db")


def test_add_dedups_on_url(tmp_path):
    store = _store(tmp_path)
    assert store.add_items([_item("https://x/1")]) == 1
    assert store.add_items([_item("https://x/1")]) == 0  # same url ignored
    assert len(store.get_recent()) == 1


def test_add_items_empty_is_a_noop(tmp_path):
    store = _store(tmp_path)
    assert store.add_items([]) == 0
    assert store.get_recent() == []


def test_add_items_counts_only_new_urls_in_mixed_batch(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item("u1")])
    assert store.add_items([_item("u1"), _item("u2"), _item("u3")]) == 2


def test_get_recent_orders_by_score(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item("u1", score=0.1), _item("u2", score=0.9)])
    assert store.get_recent()[0]["url"] == "u2"


def test_get_recent_honors_limit(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item(f"u{i}", score=float(i)) for i in range(5)])
    assert len(store.get_recent(limit=2)) == 2


def test_update_summaries(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item("u1")])
    store.update_summaries([_item("u1", score=2.0, summary="hot take")])
    row = store.get_recent()[0]
    assert row["summary"] == "hot take"
    assert row["score"] == 2.0


def test_update_summaries_skips_items_without_a_summary(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item("u1", score=1.0)])
    store.update_summaries([_item("u1", score=9.0, summary=None)])
    row = store.get_recent()[0]
    assert row["summary"] is None
    assert row["score"] == 1.0  # score is only written alongside a summary


def test_mark_shown_keeps_first_timestamp(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item("u1")])
    store.mark_shown(["u1"])
    first = store.get_recent()[0]["shown_at"]
    assert first is not None
    store.mark_shown(["u1"])
    assert store.get_recent()[0]["shown_at"] == first


def test_mark_clicked_returns_url(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item("https://x/click")])
    row_id = store.get_recent()[0]["id"]
    assert store.mark_clicked(row_id) == "https://x/click"
    assert store.get_recent()[0]["clicked_at"] is not None


def test_mark_clicked_unknown_id_returns_none(tmp_path):
    store = _store(tmp_path)
    assert store.mark_clicked(99999) is None


def test_prune_old_keeps_fresh(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item("u1")])  # fetched_at = now
    assert store.prune_old(days=30) == 0
    assert len(store.get_recent()) == 1


def test_prune_old_removes_stale_rows(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item("old"), _item("fresh")])
    stale = (datetime.now(UTC) - timedelta(days=45)).isoformat()
    store.conn.execute("UPDATE feed_items SET fetched_at = ? WHERE url = ?", (stale, "old"))
    store.conn.commit()
    assert store.prune_old(days=30) == 1
    assert [r["url"] for r in store.get_recent()] == ["fresh"]


def test_reopening_the_same_db_keeps_items(tmp_path):
    store = _store(tmp_path)
    store.add_items([_item("u1")])
    store.close()
    assert len(FeedStore(tmp_path / "feed.db").get_recent()) == 1


class TestReconnectRetry:
    """The store's only resilience mechanism — previously untested."""

    def test_run_retries_once_after_a_database_error(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_item("u1")])
        real_conn = store.conn
        calls = {"n": 0}

        class FlakyConn:
            """Fails the first execute, then the retry hits a fresh real connection."""

            def __getattr__(self, name):
                return getattr(real_conn, name)

            def execute(self, _sql, _params=()):
                calls["n"] += 1
                raise sqlite3.DatabaseError("disk I/O error")

        store._conn = FlakyConn()  # type: ignore[assignment]
        rows = store.get_recent()
        assert calls["n"] == 1
        assert [r["url"] for r in rows] == ["u1"]

    def test_run_many_retries_once_after_a_database_error(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_item("u1")])
        real_conn = store.conn
        calls = {"n": 0}

        class FlakyConn:
            def __getattr__(self, name):
                return getattr(real_conn, name)

            def executemany(self, _sql, _rows):
                calls["n"] += 1
                raise sqlite3.DatabaseError("disk I/O error")

        store._conn = FlakyConn()  # type: ignore[assignment]
        store.update_summaries([_item("u1", summary="take")])
        assert calls["n"] == 1
        assert FeedStore(tmp_path / "feed.db").get_recent()[0]["summary"] == "take"

    def test_a_persistent_error_propagates_rather_than_looping(self, tmp_path):
        """One retry, not an infinite one — a genuinely corrupt db must surface."""
        store = _store(tmp_path)
        store.add_items([_item("u1")])

        class DeadConn:
            def execute(self, *_a, **_k):
                raise sqlite3.DatabaseError("file is not a database")

            def close(self):
                pass

        store._conn = DeadConn()  # type: ignore[assignment]
        store._reconnect = lambda: None  # type: ignore[method-assign]
        with pytest.raises(sqlite3.DatabaseError):
            store.get_recent()


class TestScoreRefresh:
    def test_rerunning_refreshes_score_and_freshness(self, tmp_path):
        """INSERT OR IGNORE would freeze a day-one score for the whole 30d window."""
        store = _store(tmp_path)
        store.add_items([_item("u1", score=9.0)])
        first = store.get_recent()[0]
        store.add_items([_item("u1", score=1.0)])
        second = store.get_recent()[0]
        assert second["score"] == 1.0
        assert second["fetched_at"] >= first["fetched_at"]

    def test_upsert_preserves_engagement_and_summary(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_item("u1")])
        store.update_summaries([_item("u1", summary="take")])
        store.mark_shown(["u1"])
        store.mark_clicked(store.get_recent()[0]["id"])

        store.add_items([_item("u1", score=2.0)])  # a later refresh
        row = store.get_recent()[0]
        assert row["summary"] == "take"
        assert row["shown_at"] is not None
        assert row["clicked_at"] is not None
        assert row["score"] == 2.0

    def test_reinsert_is_not_counted_as_new(self, tmp_path):
        store = _store(tmp_path)
        assert store.add_items([_item("u1"), _item("u2")]) == 2
        assert store.add_items([_item("u1"), _item("u3")]) == 1


class TestSummarizedSince:
    def test_only_returns_summarized_rows_in_window(self, tmp_path):
        store = _store(tmp_path)
        items = [_item("fresh", summary="t"), _item("stale", summary="t"), _item("raw")]
        store.add_items(items)
        store.update_summaries(items)
        old = (datetime.now(UTC) - timedelta(days=3)).isoformat()
        store.conn.execute("UPDATE feed_items SET fetched_at = ? WHERE url = ?", (old, "stale"))
        store.conn.commit()
        cutoff = (datetime.now(UTC) - timedelta(hours=20)).isoformat()
        assert [r["url"] for r in store.get_summarized_since(cutoff)] == ["fresh"]

    def test_last_fetched_at_is_none_when_empty(self, tmp_path):
        assert _store(tmp_path).last_fetched_at() is None

    def test_last_fetched_at_returns_newest(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_item("u1")])
        assert store.last_fetched_at() == store.get_recent()[0]["fetched_at"]


class TestSectionOverviews:
    def test_roundtrip(self, tmp_path):
        store = _store(tmp_path)
        store.replace_section_overviews({"ai": "Agents everywhere.", "sports": "Padres win."})
        assert store.get_section_overviews() == {
            "ai": "Agents everywhere.",
            "sports": "Padres win.",
        }
        store.close()

    def test_empty_when_never_written(self, tmp_path):
        store = _store(tmp_path)
        assert store.get_section_overviews() == {}
        store.close()

    def test_replace_drops_types_absent_from_the_new_run(self, tmp_path):
        # Yesterday's sports paragraph must not sit above today's AI-only feed.
        store = _store(tmp_path)
        store.replace_section_overviews({"ai": "old ai", "sports": "old sports"})
        store.replace_section_overviews({"ai": "new ai"})
        assert store.get_section_overviews() == {"ai": "new ai"}
        store.close()

    def test_replace_with_empty_dict_clears_everything(self, tmp_path):
        store = _store(tmp_path)
        store.replace_section_overviews({"ai": "something"})
        store.replace_section_overviews({})
        assert store.get_section_overviews() == {}
        store.close()

    def test_overviews_survive_reopening_the_db(self, tmp_path):
        store = _store(tmp_path)
        store.replace_section_overviews({"ai": "persisted"})
        store.close()
        reopened = _store(tmp_path)
        assert reopened.get_section_overviews() == {"ai": "persisted"}
        reopened.close()

    def test_table_is_created_on_a_preexisting_feed_db(self, tmp_path):
        # Databases written before this table existed must not need a migration.
        store = _store(tmp_path)
        store.add_items([_item("https://x/1")])
        store.close()
        reopened = _store(tmp_path)
        reopened.replace_section_overviews({"ai": "fine"})
        assert reopened.get_section_overviews() == {"ai": "fine"}
        reopened.close()


class TestPlainTextBackfill:
    def _seed_raw(self, tmp_path, title, snippet):
        """Insert a row the way an older build would have — markup intact."""
        store = _store(tmp_path)
        store.add_items([_item("https://x/1")])
        store.conn.execute(
            "UPDATE feed_items SET title = ?, snippet = ? WHERE url = ?",
            (title, snippet, "https://x/1"),
        )
        store.conn.execute("PRAGMA user_version = 0")
        store.conn.commit()
        store.close()
        return _store(tmp_path)

    def test_strips_markup_left_by_an_older_build(self, tmp_path):
        store = self._seed_raw(tmp_path, "Ben &amp; Jerry", "<p>Hello <b>world</b></p>")
        row = store.get_recent()[0]
        assert row["title"] == "Ben & Jerry"
        assert row["snippet"] == "Hello world"
        store.close()

    def test_marks_the_database_migrated(self, tmp_path):
        store = self._seed_raw(tmp_path, "<p>x</p>", "<p>y</p>")
        store.get_recent()
        assert int(store.conn.execute("PRAGMA user_version").fetchone()[0]) == 2
        store.close()

    def test_does_not_rerun_once_migrated(self, tmp_path):
        store = self._seed_raw(tmp_path, "T", "<p>clean me</p>")
        store.get_recent()
        # Markup written *after* the migration is left alone — no repeat pass.
        store.conn.execute("UPDATE feed_items SET snippet = '<p>later</p>'")
        store.conn.commit()
        store.close()
        reopened = _store(tmp_path)
        assert reopened.get_recent()[0]["snippet"] == "<p>later</p>"
        reopened.close()

    def test_title_that_is_only_markup_keeps_its_original(self, tmp_path):
        # Blanking the title would leave an unreadable row in the UI.
        store = self._seed_raw(tmp_path, "<p></p>", "body")
        assert store.get_recent()[0]["title"] == "<p></p>"
        store.close()

    def test_clean_rows_are_untouched(self, tmp_path):
        store = self._seed_raw(tmp_path, "Plain title", "Plain body")
        row = store.get_recent()[0]
        assert (row["title"], row["snippet"]) == ("Plain title", "Plain body")
        store.close()

    def test_null_snippet_survives_the_backfill(self, tmp_path):
        store = self._seed_raw(tmp_path, "Ben &amp; Jerry", None)
        row = store.get_recent()[0]
        assert row["title"] == "Ben & Jerry"
        assert row["snippet"] is None
        store.close()

    def test_fresh_database_is_marked_current(self, tmp_path):
        store = _store(tmp_path)
        store.get_recent()
        assert int(store.conn.execute("PRAGMA user_version").fetchone()[0]) == 2
        store.close()


class TestBackfillFailureSafety:
    def test_failure_leaves_no_open_transaction_and_no_partial_write(self, tmp_path):
        """A swallowed error must roll back: the half-done pass otherwise holds a
        write lock the other process blocks on, and rides out on the next commit."""
        store = _store(tmp_path)
        store.add_items([_item("https://x/1")])
        store.conn.execute(
            "UPDATE feed_items SET title = ?, snippet = ? WHERE url = ?",
            ("<p>dirty</p>", "<p>body</p>", "https://x/1"),
        )
        store.conn.execute("PRAGMA user_version = 0")
        store.conn.commit()
        store.close()

        reopened = _store(tmp_path)

        # Fail the backfill after its SELECT, mid-write.
        original = FeedStore._backfill_plain_text

        def half_then_fail(self):
            self.conn.execute("UPDATE feed_items SET title = 'half'")
            raise sqlite3.OperationalError("database is locked")

        FeedStore._backfill_plain_text = half_then_fail
        try:
            reopened.get_recent()  # triggers connect -> _init_schema -> _migrate
        finally:
            FeedStore._backfill_plain_text = original

        assert reopened.conn.in_transaction is False
        assert reopened.get_recent()[0]["title"] == "<p>dirty</p>"
        assert int(reopened.conn.execute("PRAGMA user_version").fetchone()[0]) == 0
        reopened.close()

    def test_a_second_connection_can_still_write_after_a_failed_backfill(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_item("https://x/1")])
        store.conn.execute("PRAGMA user_version = 0")
        store.conn.commit()
        store.close()

        original = FeedStore._backfill_plain_text

        def half_then_fail(self):
            self.conn.execute("UPDATE feed_items SET title = 'half'")
            raise sqlite3.OperationalError("database is locked")

        FeedStore._backfill_plain_text = half_then_fail
        first = _store(tmp_path)
        try:
            first.get_recent()
        finally:
            FeedStore._backfill_plain_text = original

        second = _store(tmp_path)
        second.add_items([_item("https://x/2")])  # would raise "database is locked"
        assert len(second.get_recent()) == 2
        second.close()
        first.close()


# --- Spec 006: Store migration ---------------------------------------------------

_LEGACY_FEED_ITEMS = """
    CREATE TABLE feed_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        url TEXT NOT NULL UNIQUE,
        source_label TEXT NOT NULL,
        type TEXT NOT NULL,
        title TEXT NOT NULL,
        snippet TEXT,
        published_at TEXT,
        fetched_at TEXT NOT NULL,
        score REAL NOT NULL DEFAULT 0,
        summary TEXT,
        shown_at TEXT,
        clicked_at TEXT
    )
"""


def _legacy_db(tmp_path, version, *, title="A &amp; B", with_rank_why=False):
    """A feed.db as a pre-006 build left it: no rank_why, no signal tables."""
    path = tmp_path / "feed.db"
    conn = sqlite3.connect(path)
    conn.execute(_LEGACY_FEED_ITEMS)
    if with_rank_why:
        conn.execute("ALTER TABLE feed_items ADD COLUMN rank_why TEXT")
    conn.execute(
        """INSERT INTO feed_items (url, source_label, type, title, snippet, fetched_at)
           VALUES ('https://x/1', 's', 'ai', ?, 'snip', ?)""",
        (title, datetime.now(UTC).isoformat()),
    )
    conn.execute(f"PRAGMA user_version = {version}")
    conn.commit()
    conn.close()
    return path


def _version(store):
    return int(store.conn.execute("PRAGMA user_version").fetchone()[0])


def _tables(store):
    rows = store.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {r[0] for r in rows}


def _columns(store):
    return {r[1] for r in store.conn.execute("PRAGMA table_info(feed_items)").fetchall()}


def _fail_alter(monkeypatch):
    def boom(_self):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(FeedStore, "_add_rank_why_column", boom)


class TestStoreMigration:
    def test_a_v1_db_upgrades_without_rerunning_the_backfill(self, tmp_path):
        store = FeedStore(_legacy_db(tmp_path, 1))
        assert _version(store) == 2
        assert "rank_why" in _columns(store)
        assert {"feed_signals", "feed_saves"} <= _tables(store)
        assert store.get_recent()[0]["title"] == "A &amp; B"
        store.close()

    def test_a_v0_db_runs_both_steps(self, tmp_path):
        store = FeedStore(_legacy_db(tmp_path, 0))
        assert store.get_recent()[0]["title"] == "A & B"
        assert _version(store) == 2
        store.close()

    def test_a_fresh_db_is_current(self, tmp_path):
        store = _store(tmp_path)
        assert _version(store) == 2
        assert "rank_why" in _columns(store)
        store.close()

    def test_a_column_added_by_another_process_counts_as_migrated(self, tmp_path):
        store = FeedStore(_legacy_db(tmp_path, 1, with_rank_why=True))
        assert _version(store) == 2
        assert store._has_rank_why is True
        store.close()

    def test_the_migration_race_counts_as_migrated(self, tmp_path, monkeypatch):
        """table_info says no column, then the ALTER finds the other process got there first."""
        path = _legacy_db(tmp_path, 1, with_rank_why=True)
        real = FeedStore._feed_item_columns
        calls = {"n": 0}

        def stale_first(self):
            calls["n"] += 1
            cols = real(self)
            return cols - {"rank_why"} if calls["n"] == 1 else cols

        monkeypatch.setattr(FeedStore, "_feed_item_columns", stale_first)
        store = FeedStore(path)
        assert _version(store) == 2
        assert store._has_rank_why is True
        store.close()

    def test_an_unrelated_alter_error_is_not_mistaken_for_the_race(self, tmp_path, monkeypatch):
        path = _legacy_db(tmp_path, 1)

        def disk_error(_self):
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(FeedStore, "_feed_item_columns", lambda _self: {"id"})
        monkeypatch.setattr(FeedStore, "_alter_add_rank_why", disk_error)
        store = FeedStore(path)
        assert _version(store) == 1
        store.close()

    @pytest.mark.parametrize(("start", "after"), [(1, 1), (0, 1)])
    def test_a_failed_step_degrades_keeps_completed_steps_and_retries(
        self, tmp_path, monkeypatch, caplog, start, after
    ):
        path = _legacy_db(tmp_path, start)
        with monkeypatch.context() as m:
            _fail_alter(m)
            store = FeedStore(path)
            with caplog.at_level("WARNING", logger="secondbrain.stores.feed"):
                assert _version(store) == after
            assert store._has_rank_why is False
            assert store.conn.in_transaction is False
            # The backfill ran exactly once, from v0, and is never repeated.
            assert store.get_recent()[0]["title"] == ("A & B" if start == 0 else "A &amp; B")
            store.close()
        assert any("migration" in r.getMessage() for r in caplog.records)

        reopened = FeedStore(path)
        assert _version(reopened) == 2
        assert reopened._has_rank_why is True
        assert reopened.get_recent()[0]["title"] == ("A & B" if start == 0 else "A &amp; B")
        reopened.close()

    def test_the_signal_check_ties_channels_to_values(self, tmp_path):
        store = _store(tmp_path)
        insert = (
            "INSERT INTO feed_signals (item_url, channel, value, source_label, created_at)"
            " VALUES ('u', ?, ?, 's', 'now')"
        )
        for channel, value in [("thumb", "up"), ("click", "click"), ("save", "save")]:
            store.conn.execute(insert, (channel, value))
        for channel, value in [("thumb", "click"), ("click", "up"), ("save", "down"), ("x", "up")]:
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(insert.replace("'u'", "'v'"), (channel, value))
        store.close()


# --- Spec 006: rank_why persistence ------------------------------------------------


def _why(keywords=("agents",), score=1.2):
    return {
        "trust": 0.8,
        "keywords": [{"keyword": k, "weight": 2.0} for k in keywords],
        "recency": 0.5,
        "score": score,
    }


def _ranked(url, why=None, source="s"):
    it = _item(url)
    it.source_label = source
    it.rank_why = why if why is not None else _why()
    return it


def _stored_why(store, url):
    row = store.conn.execute("SELECT rank_why FROM feed_items WHERE url = ?", (url,)).fetchone()
    return None if row["rank_why"] is None else json.loads(row["rank_why"])


class TestRankWhyPersistence:
    def test_add_items_stores_rank_why(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1", _why(("agents", "Claude")))])
        assert _stored_why(store, "u1") == _why(("agents", "Claude"))
        store.close()

    def test_an_unranked_item_stores_null(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_item("u1")])
        assert _stored_why(store, "u1") is None
        store.close()

    def test_a_reranked_item_gets_a_fresh_rank_why_and_keeps_its_vote(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1", _why(("agents",), score=1.2))])
        store.conn.execute(
            """INSERT INTO feed_signals (item_url, channel, value, source_label, created_at)
               VALUES ('u1', 'thumb', 'up', 's', 'yesterday')"""
        )
        store.conn.commit()

        store.add_items([_ranked("u1", _why(("Claude",), score=0.4))])

        assert _stored_why(store, "u1") == _why(("Claude",), score=0.4)
        vote = store.conn.execute(
            "SELECT value FROM feed_signals WHERE item_url = 'u1' AND channel = 'thumb'"
        ).fetchone()
        assert vote["value"] == "up"
        store.close()

    def test_update_summaries_leaves_rank_why_alone(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1")])
        store.update_summaries([_item("u1", score=1.2, summary="take")])
        assert _stored_why(store, "u1") == _why()
        store.close()

    def test_degraded_mode_add_items_omits_rank_why(self, tmp_path, monkeypatch):
        path = _legacy_db(tmp_path, 1)
        _fail_alter(monkeypatch)
        store = FeedStore(path)
        assert store.add_items([_ranked("https://x/new")]) == 1
        assert "rank_why" not in store.get_recent()[0]
        assert {r["url"] for r in store.get_recent()} == {"https://x/1", "https://x/new"}
        store.close()


# --- Spec 006: signals ---------------------------------------------------------------


class FaultyConn:
    """A real connection that raises OperationalError on statements containing `needle`.

    Delegates the context-manager protocol so `with self.conn:` commits or rolls
    back the real transaction.
    """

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


def _signals(store, url=None):
    sql = "SELECT * FROM feed_signals" + (" WHERE item_url = ?" if url else "")
    rows = store.conn.execute(sql, (url,) if url else ()).fetchall()
    return {r["channel"]: dict(r) for r in rows}


def _id(store, url):
    return store.conn.execute("SELECT id FROM feed_items WHERE url = ?", (url,)).fetchone()["id"]


@pytest.fixture
def clock(monkeypatch):
    """Controls the store's clock: set clock.now to a datetime."""

    class Clock:
        now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)

    c = Clock()
    monkeypatch.setattr("secondbrain.stores.feed._now", lambda: c.now)
    return c


class TestGetItem:
    def test_returns_the_row(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1")])
        assert store.get_item(_id(store, "u1"))["url"] == "u1"
        store.close()

    def test_unknown_id_is_none(self, tmp_path):
        assert _store(tmp_path).get_item(99999) is None


class TestVotes:
    def test_upvote_records_a_thumb_with_the_rank_time_snapshot_case_preserved(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1", _why(("agents", "Claude")), source="Simon Willison")])
        assert store.set_vote(_id(store, "u1"), "up") is True
        rows = store.conn.execute("SELECT * FROM feed_signals WHERE item_url = 'u1'").fetchall()
        assert len(rows) == 1
        row = rows[0]
        assert (row["channel"], row["value"], row["source_label"]) == (
            "thumb",
            "up",
            "Simon Willison",
        )
        assert json.loads(row["keywords"]) == ["agents", "Claude"]
        store.close()

    def test_resending_keeps_the_timestamp_and_a_change_refreshes_it(self, tmp_path, clock):
        store = _store(tmp_path)
        store.add_items([_ranked("u1", _why(("agents",)))])
        item_id = _id(store, "u1")
        t0 = clock.now
        store.set_vote(item_id, "up")

        clock.now = t0 + timedelta(hours=1)
        store.set_vote(item_id, "up")
        assert _signals(store, "u1")["thumb"]["created_at"] == t0.isoformat()

        # A re-rank between votes changes the snapshot a vote change picks up.
        store.add_items([_ranked("u1", _why(("Claude",)))])
        clock.now = t0 + timedelta(hours=2)
        store.set_vote(item_id, "down")
        thumb = _signals(store, "u1")["thumb"]
        assert thumb["value"] == "down"
        assert thumb["created_at"] == (t0 + timedelta(hours=2)).isoformat()
        assert json.loads(thumb["keywords"]) == ["Claude"]
        store.close()

    def test_clearing_a_vote_leaves_click_and_save_alone(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1")])
        item_id = _id(store, "u1")
        store.mark_clicked(item_id)
        store.record_signal(item_id, "save", "save")
        store.set_vote(item_id, "up")
        before = _signals(store, "u1")

        assert store.set_vote(item_id, "none") is True
        after = _signals(store, "u1")
        assert "thumb" not in after
        assert after["click"] == before["click"]
        assert after["save"] == before["save"]

        assert store.set_vote(item_id, "none") is True
        assert _signals(store, "u1") == after
        store.close()

    def test_a_row_ranked_before_this_release_votes_with_empty_keywords(self, tmp_path, caplog):
        store = _store(tmp_path)
        store.add_items([_item("https://x/old")])  # rank_why NULL
        with caplog.at_level("INFO", logger="secondbrain.stores.feed"):
            store.set_vote(_id(store, "https://x/old"), "up")
        assert json.loads(_signals(store, "https://x/old")["thumb"]["keywords"]) == []
        assert any("https://x/old" in r.getMessage() for r in caplog.records)
        store.close()

    def test_malformed_rank_why_snapshots_empty_keywords(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_item("u1")])
        store.conn.execute("UPDATE feed_items SET rank_why = '{not json'")
        store.conn.commit()
        store.set_vote(_id(store, "u1"), "up")
        assert json.loads(_signals(store, "u1")["thumb"]["keywords"]) == []
        store.close()

    def test_degraded_mode_votes_with_empty_keywords(self, tmp_path, monkeypatch):
        path = _legacy_db(tmp_path, 1)
        _fail_alter(monkeypatch)
        store = FeedStore(path)
        assert store.set_vote(_id(store, "https://x/1"), "up") is True
        assert json.loads(_signals(store, "https://x/1")["thumb"]["keywords"]) == []
        store.close()

    def test_voting_on_an_unknown_item_writes_nothing(self, tmp_path):
        store = _store(tmp_path)
        assert store.set_vote(99999, "up") is False
        assert _signals(store) == {}
        store.close()

    def test_a_database_failure_on_vote_raises_and_writes_nothing(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1")])
        item_id = _id(store, "u1")
        store._conn = FaultyConn(store.conn, "INSERT INTO feed_signals")  # type: ignore[assignment]
        with pytest.raises(sqlite3.OperationalError):
            store.set_vote(item_id, "up")
        store._conn = store._conn._real
        assert store.conn.in_transaction is False
        assert _signals(store) == {}
        store.close()


class TestClicks:
    def test_only_the_first_click_is_a_signal_with_the_snapshot(self, tmp_path, clock):
        store = _store(tmp_path)
        store.add_items([_ranked("u1", _why(("agents",)), source="Latent Space")])
        item_id = _id(store, "u1")
        first = clock.now
        assert store.mark_clicked(item_id) == "u1"
        clock.now = first + timedelta(minutes=5)
        assert store.mark_clicked(item_id) == "u1"

        rows = store.conn.execute("SELECT * FROM feed_signals WHERE item_url = 'u1'").fetchall()
        assert [(r["channel"], r["value"]) for r in rows] == [("click", "click")]
        assert rows[0]["source_label"] == "Latent Space"
        assert json.loads(rows[0]["keywords"]) == ["agents"]
        assert rows[0]["created_at"] == first.isoformat()
        assert store.get_item(item_id)["clicked_at"] == first.isoformat()
        store.close()

    def test_a_click_is_atomic(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1")])
        item_id = _id(store, "u1")
        store._conn = FaultyConn(store.conn, "INSERT INTO feed_signals")  # type: ignore[assignment]
        with pytest.raises(sqlite3.OperationalError):
            store.mark_clicked(item_id)
        store._conn = store._conn._real
        assert store.get_item(item_id)["clicked_at"] is None
        assert _signals(store) == {}
        store.close()

    def test_clicking_an_unknown_item_writes_nothing(self, tmp_path):
        store = _store(tmp_path)
        assert store.mark_clicked(99999) is None
        assert _signals(store) == {}
        store.close()


class TestRecordSignal:
    def test_a_save_signal_carries_the_snapshot(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1", _why(("eval",)), source="Import AI")])
        store.record_signal(_id(store, "u1"), "save", "save")
        save = _signals(store, "u1")["save"]
        assert (save["value"], save["source_label"]) == ("save", "Import AI")
        assert json.loads(save["keywords"]) == ["eval"]
        store.close()

    def test_a_repeat_save_signal_keeps_the_first_row(self, tmp_path, clock):
        store = _store(tmp_path)
        store.add_items([_ranked("u1")])
        item_id = _id(store, "u1")
        first = clock.now
        store.record_signal(item_id, "save", "save")
        clock.now = first + timedelta(hours=1)
        store.record_signal(item_id, "save", "save")
        assert _signals(store, "u1")["save"]["created_at"] == first.isoformat()
        store.close()

    def test_an_unknown_item_is_a_noop(self, tmp_path):
        store = _store(tmp_path)
        store.record_signal(99999, "save", "save")
        assert _signals(store) == {}
        store.close()


# --- Property: one signal per channel (RuleBasedStateMachine) ---------------------


class _InsertNotUpsertStore(FeedStore):
    """Planted bug: set_vote inserts (keeping the first vote) instead of upserting."""

    def set_vote(self, item_id, vote):
        row = self.get_item(item_id)
        if row is None:
            return False
        with self.conn:
            if vote == "none":
                self.conn.execute(
                    "DELETE FROM feed_signals WHERE item_url = ? AND channel = 'thumb'",
                    (row["url"],),
                )
            else:
                self.conn.execute(
                    """INSERT OR IGNORE INTO feed_signals
                       (item_url, channel, value, source_label, created_at)
                       VALUES (?, 'thumb', ?, ?, 'now')""",
                    (row["url"], vote, row["source_label"]),
                )
        return True


class SignalMachine(RuleBasedStateMachine):
    store_cls: type[FeedStore] = FeedStore

    def __init__(self):
        super().__init__()
        self._dir = tempfile.TemporaryDirectory()
        self.store = self.store_cls(Path(self._dir.name) / "feed.db")
        self.store.add_items([_ranked("u1")])
        self.item_id = _id(self.store, "u1")
        self.oracle = {"thumb": None, "click": False, "save": False}

    @rule(vote=st.sampled_from(["up", "down", "none"]))
    def vote(self, vote):
        assert self.store.set_vote(self.item_id, vote) is True
        self.oracle["thumb"] = None if vote == "none" else vote

    @rule()
    def click(self):
        self.store.mark_clicked(self.item_id)
        self.oracle["click"] = True

    @rule()
    def save(self):
        self.store.record_signal(self.item_id, "save", "save")
        self.oracle["save"] = True

    @invariant()
    def matches_the_oracle(self):
        rows = self.store.conn.execute(
            "SELECT channel, value FROM feed_signals WHERE item_url = 'u1'"
        ).fetchall()
        channels = [r["channel"] for r in rows]
        assert len(channels) == len(set(channels))
        by_channel = {r["channel"]: r["value"] for r in rows}
        assert by_channel.get("thumb") == self.oracle["thumb"]
        assert ("click" in by_channel) == self.oracle["click"]
        assert ("save" in by_channel) == self.oracle["save"]

    def teardown(self):
        self.store.close()
        self._dir.cleanup()


TestSignalMachine = SignalMachine.TestCase
TestSignalMachine.settings = hyp_settings(max_examples=50, stateful_step_count=20, deadline=None)


def test_signal_machine_planted_bug_control_fails():
    """Deterministic witness: up then down must expose an insert-not-upsert set_vote."""

    class Buggy(SignalMachine):
        store_cls = _InsertNotUpsertStore

    machine = Buggy()
    try:
        machine.vote("up")
        machine.matches_the_oracle()
        machine.vote("down")
        with pytest.raises(AssertionError):
            machine.matches_the_oracle()
    finally:
        machine.teardown()


# --- Spec 006: save claims -----------------------------------------------------------


T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def _iso(dt):
    return dt.isoformat()


def _save_row(store, url):
    row = store.conn.execute("SELECT * FROM feed_saves WHERE url = ?", (url,)).fetchone()
    return dict(row) if row is not None else None


def _seed_save(store, url, requested_at, completed_at=None, wiki_path=None, error=None):
    store.conn.execute(
        "INSERT INTO feed_saves VALUES (?, ?, ?, ?, ?)",
        (url, requested_at, completed_at, wiki_path, error),
    )
    store.conn.commit()


class TestClaimSave:
    def test_a_fresh_url_is_claimed_with_its_token(self, tmp_path):
        store = _store(tmp_path)
        claim = store.claim_save("u1", _iso(T0), page_exists=False)
        assert claim == SaveClaim(ok=True, token=_iso(T0))
        assert _save_row(store, "u1") == {
            "url": "u1",
            "requested_at": _iso(T0),
            "completed_at": None,
            "wiki_path": None,
            "error": None,
        }
        store.close()

    def test_a_claim_over_an_error_row_resets_it(self, tmp_path):
        store = _store(tmp_path)
        _seed_save(store, "u1", _iso(T0 - timedelta(minutes=1)), error="blocked")
        claim = store.claim_save("u1", _iso(T0), page_exists=False)
        assert claim.ok and claim.token == _iso(T0)
        row = _save_row(store, "u1")
        assert (row["requested_at"], row["error"], row["completed_at"]) == (_iso(T0), None, None)
        store.close()

    @pytest.mark.parametrize(
        ("age", "ok"),
        [
            (timedelta(minutes=14, seconds=59), False),
            (timedelta(minutes=15), True),
            (timedelta(minutes=16), True),
        ],
    )
    def test_a_stale_pending_claim_becomes_claimable_at_15_minutes(self, tmp_path, age, ok):
        store = _store(tmp_path)
        _seed_save(store, "u1", _iso(T0 - age))
        claim = store.claim_save("u1", _iso(T0), page_exists=False)
        if ok:
            assert claim == SaveClaim(ok=True, token=_iso(T0))
        else:
            assert claim == SaveClaim(ok=False, token=None, reason="in_progress")
            assert _save_row(store, "u1")["requested_at"] == _iso(T0 - age)
        store.close()

    def test_a_saved_page_that_exists_is_not_claimable(self, tmp_path):
        store = _store(tmp_path)
        _seed_save(store, "u1", _iso(T0 - timedelta(days=1)), _iso(T0), "Wiki/x.md")
        claim = store.claim_save("u1", _iso(T0), page_exists=True)
        assert claim == SaveClaim(ok=False, token=None, reason="saved", wiki_path="Wiki/x.md")
        store.close()

    def test_a_saved_page_that_is_gone_is_claimable(self, tmp_path):
        store = _store(tmp_path)
        _seed_save(store, "u1", _iso(T0 - timedelta(days=1)), _iso(T0), "Wiki/x.md")
        claim = store.claim_save("u1", _iso(T0), page_exists=False)
        assert claim.ok
        row = _save_row(store, "u1")
        assert (row["completed_at"], row["wiki_path"]) == (None, None)
        store.close()


class TestSaveLifecycle:
    def test_release_removes_only_the_matching_claim(self, tmp_path):
        store = _store(tmp_path)
        store.claim_save("u1", _iso(T0), page_exists=False)
        store.release_save("u1", "some other token")
        assert _save_row(store, "u1") is not None
        store.release_save("u1", _iso(T0))
        assert _save_row(store, "u1") is None
        store.close()

    def test_complete_sets_the_path_and_clears_the_error(self, tmp_path, clock):
        store = _store(tmp_path)
        _seed_save(store, "u1", _iso(T0), error=None)
        store.complete_save("u1", _iso(T0), "Wiki/x.md")
        row = _save_row(store, "u1")
        assert (row["wiki_path"], row["error"]) == ("Wiki/x.md", None)
        assert row["completed_at"] == clock.now.isoformat()
        store.close()

    def test_fail_records_the_error(self, tmp_path):
        store = _store(tmp_path)
        store.claim_save("u1", _iso(T0), page_exists=False)
        store.fail_save("u1", _iso(T0), "Content blocked by safety audit: x")
        assert _save_row(store, "u1")["error"] == "Content blocked by safety audit: x"
        store.close()

    @pytest.mark.parametrize("outcome", ["fail", "complete"])
    def test_a_late_callback_from_a_superseded_claim_changes_nothing(self, tmp_path, outcome):
        store = _store(tmp_path)
        token_a = _iso(T0 - timedelta(minutes=20))
        _seed_save(store, "u1", token_a)
        token_b = store.claim_save("u1", _iso(T0), page_exists=False).token
        assert token_b == _iso(T0)
        before = _save_row(store, "u1")

        if outcome == "fail":
            store.fail_save("u1", token_a, "boom")
        else:
            store.complete_save("u1", token_a, "Wiki/x.md")

        assert _save_row(store, "u1") == before
        store.close()


class TestSaveStateOnRead:
    def _state(self, store, url):
        return next(r for r in store.get_recent() if r["url"] == url)

    def test_save_state_mapping(self, tmp_path, clock):
        clock.now = T0
        store = _store(tmp_path)
        urls = ["none", "pending", "stale", "edge", "failed", "saved"]
        store.add_items([_ranked(u) for u in urls])
        _seed_save(store, "pending", _iso(T0 - timedelta(minutes=14, seconds=59)))
        _seed_save(store, "stale", _iso(T0 - timedelta(minutes=16)))
        _seed_save(store, "edge", _iso(T0 - timedelta(minutes=15)))
        _seed_save(store, "failed", _iso(T0), error="blocked")
        _seed_save(store, "saved", _iso(T0), _iso(T0), "Wiki/x.md")

        got = {u: self._state(store, u) for u in urls}
        assert {u: r["save_state"] for u, r in got.items()} == {
            "none": "none",
            "pending": "pending",
            "stale": "failed",
            "edge": "failed",
            "failed": "failed",
            "saved": "saved",
        }
        assert got["saved"]["wiki_path"] == "Wiki/x.md"
        assert got["failed"]["save_error"] == "blocked"
        assert got["none"]["wiki_path"] is None and got["none"]["save_error"] is None
        store.close()

    def test_vote_is_on_the_row(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1"), _ranked("u2")])
        store.set_vote(_id(store, "u1"), "down")
        assert self._state(store, "u1")["vote"] == "down"
        assert self._state(store, "u2")["vote"] is None
        store.close()

    def test_vote_and_saved_state_survive_the_item_prune(self, tmp_path):
        store = _store(tmp_path)
        store.add_items([_ranked("u1")])
        store.set_vote(_id(store, "u1"), "up")
        _seed_save(store, "u1", _iso(T0), _iso(T0), "Wiki/x.md")
        old = (datetime.now(UTC) - timedelta(days=31)).isoformat()
        store.conn.execute("UPDATE feed_items SET fetched_at = ?", (old,))
        store.conn.commit()

        assert store.prune_old(30) == 1
        store.add_items([_ranked("u1")])
        row = self._state(store, "u1")
        assert (row["vote"], row["save_state"], row["wiki_path"]) == ("up", "saved", "Wiki/x.md")
        store.close()


def _race(path, url, now_iso):
    """Two stores on one db claim `url` at the same instant."""
    barrier = threading.Barrier(2)
    results: list[SaveClaim] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def claim():
        store = FeedStore(path)
        try:
            _ = store.conn  # connect (and migrate) before the race starts
            barrier.wait()
            result = store.claim_save(url, now_iso, page_exists=False)
            with lock:
                results.append(result)
        except BaseException as exc:  # surfaced below
            errors.append(exc)
        finally:
            store.close()

    threads = [threading.Thread(target=claim) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    return results


def test_claim_save_is_exclusive_under_concurrency(tmp_path):
    path = tmp_path / "feed.db"
    setup = FeedStore(path)
    stale = _iso(T0 - timedelta(minutes=30))
    for i in range(50):
        _seed_save(setup, f"error-{i}", stale, error="blocked")
        _seed_save(setup, f"stale-{i}", stale)
    setup.close()

    for i in range(50):
        for url in (f"fresh-{i}", f"error-{i}", f"stale-{i}"):
            results = _race(path, url, _iso(T0))
            assert sorted(r.ok for r in results) == [False, True], (url, results)
            loser = next(r for r in results if not r.ok)
            assert loser.reason == "in_progress", (url, loser)
