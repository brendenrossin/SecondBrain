"""Transient feed item store (SQLite, WAL).

Feed items are derived data, never vault content — they are re-fetchable, pruned at
30 days, and the vault stays the source of truth for anything the user chooses to keep.
"""

import contextlib
import json
import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from secondbrain.feed.models import FeedItem
from secondbrain.feed.text import strip_html

logger = logging.getLogger(__name__)

_SCHEMA_VERSION = 2

SignalChannel = Literal["thumb", "click", "save"]
SignalValue = Literal["up", "down", "click", "save"]

# One row per (url, channel). A different value replaces the row with a fresh
# timestamp and snapshot; the same value is a no-op, so a re-sent vote keeps its
# created_at and only the first click or save ever counts.
_UPSERT_SIGNAL = """
    INSERT INTO feed_signals (item_url, channel, value, source_label, keywords, created_at)
    VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT(item_url, channel) DO UPDATE SET
        value = excluded.value,
        source_label = excluded.source_label,
        keywords = excluded.keywords,
        created_at = excluded.created_at
    WHERE feed_signals.value != excluded.value
"""


# A claim with no completion after this long is treated as lost (e.g. the API
# restarted mid-job): it reads as "failed" and can be claimed again.
_SAVE_STALE_AFTER = timedelta(minutes=15)

# One conditional upsert, so a claim is exclusive across connections without locks
# (spec 006 Decision 4). Claimable: a failed save, a stale pending claim, or a
# completed save whose page is gone from the vault.
_CLAIM_SAVE = """
    INSERT INTO feed_saves (url, requested_at) VALUES (?, ?)
    ON CONFLICT(url) DO UPDATE SET requested_at = excluded.requested_at,
                                   completed_at = NULL, wiki_path = NULL, error = NULL
    WHERE feed_saves.error IS NOT NULL
       OR (feed_saves.completed_at IS NULL AND feed_saves.requested_at <= ?)
       OR (feed_saves.completed_at IS NOT NULL AND ? = 0)
"""


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class SaveClaim:
    """The outcome of claim_save."""

    ok: bool
    token: str | None  # the claim's requested_at when ok
    reason: Literal["saved", "in_progress"] | None = None
    wiki_path: str | None = None  # set when reason == "saved"


def _save_state(row: dict[str, Any], stale_before: str) -> str:
    """saved | failed | pending | none, from the joined feed_saves columns (Decision 7)."""
    if row["save_requested_at"] is None:
        return "none"
    if row["save_completed_at"] is not None:
        return "saved"
    if row["save_error"] is not None or row["save_requested_at"] <= stale_before:
        return "failed"
    return "pending"


class FeedStore:
    """SQLite-based store for fetched feed items, deduped on URL."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._conn: sqlite3.Connection | None = None
        # Whether feed_items has rank_why on this connection. False only in the
        # degraded mode a failed v2 migration leaves behind (spec 006 Decision 6).
        self._has_rank_why = False

    @property
    def conn(self) -> sqlite3.Connection:
        """Get or create the database connection."""
        if self._conn is None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA wal_autocheckpoint=1000")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._init_schema()
            self._has_rank_why = "rank_why" in self._feed_item_columns()
        return self._conn

    def _reconnect(self) -> None:
        """Close and discard the current connection so the next access creates a fresh one."""
        if self._conn is not None:
            with contextlib.suppress(Exception):
                self._conn.close()
            self._conn = None

    def _run(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        """Execute one statement, reconnecting and retrying once on a database error."""
        try:
            return self.conn.execute(sql, params)
        except sqlite3.DatabaseError:
            logger.warning("FeedStore: DatabaseError, reconnecting")
            self._reconnect()
            return self.conn.execute(sql, params)

    def _run_many(self, sql: str, params_seq: Iterable[tuple[Any, ...]]) -> sqlite3.Cursor:
        """Execute one statement over many parameter tuples, retrying once on error."""
        rows = list(params_seq)
        try:
            return self.conn.executemany(sql, rows)
        except sqlite3.DatabaseError:
            logger.warning("FeedStore: DatabaseError on batch, reconnecting")
            self._reconnect()
            return self.conn.executemany(sql, rows)

    def _count(self) -> int:
        row = self._run("SELECT COUNT(*) AS n FROM feed_items").fetchone()
        return int(row["n"])

    def _init_schema(self) -> None:
        """Initialize the database schema."""
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS feed_items (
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
            );
            CREATE INDEX IF NOT EXISTS idx_feed_score ON feed_items(score DESC);
            CREATE INDEX IF NOT EXISTS idx_feed_fetched ON feed_items(fetched_at);

            CREATE TABLE IF NOT EXISTS feed_section_overviews (
                type TEXT PRIMARY KEY,
                overview TEXT NOT NULL,
                generated_at TEXT NOT NULL
            );

            -- User intent (spec 006, ADR-014). Keyed by URL with no foreign key to
            -- feed_items, so the 30-day item prune never touches these rows.
            CREATE TABLE IF NOT EXISTS feed_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_url TEXT NOT NULL,
                channel TEXT NOT NULL,
                value TEXT NOT NULL,
                source_label TEXT NOT NULL,
                keywords TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                UNIQUE (item_url, channel),
                CHECK ((channel = 'thumb' AND value IN ('up', 'down'))
                    OR (channel = 'click' AND value = 'click')
                    OR (channel = 'save' AND value = 'save'))
            );
            CREATE TABLE IF NOT EXISTS feed_saves (
                url TEXT PRIMARY KEY,
                requested_at TEXT NOT NULL,
                completed_at TEXT,
                wiki_path TEXT,
                error TEXT
            );
        """)
        self.conn.commit()
        self._migrate()

    def _migrate(self) -> None:
        """Run ordered one-time steps, each committing with its own PRAGMA user_version.

        v1 strips HTML from rows stored before `fetch` cleaned text at ingestion.
        A refresh only rewrites items still present in their source feed, so an
        article that has since aged out of its RSS window would otherwise keep
        raw markup on screen until the 30-day prune reached it.

        v2 adds `feed_items.rank_why` (spec 006).

        A failed step logs a warning and stops, leaving user_version at the last
        completed step: the v1 backfill isn't idempotent, so it must never run
        twice. The next open retries the remaining steps.

        Uses `self.conn` directly rather than the `_run` helpers on purpose: this
        runs inside `_init_schema`, and `_run`'s reconnect would re-enter the
        `conn` property and recurse until the stack blew.
        """
        steps = ((1, self._backfill_plain_text), (2, self._add_rank_why_column))
        try:
            version = int(self.conn.execute("PRAGMA user_version").fetchone()[0])
        except sqlite3.Error:
            logger.warning("FeedStore: cannot read schema version", exc_info=True)
            return
        for target, step in steps:
            if version >= target:
                continue
            try:
                step()
                # PRAGMA user_version is transactional, so it commits with the rows
                # it describes — never a bumped version over unwritten data.
                self.conn.execute(f"PRAGMA user_version = {target}")
                self.conn.commit()
            except sqlite3.Error:
                # Roll back, or the half-finished step stays pending on this
                # connection: it holds a write lock the other process blocks on, and
                # the next unrelated commit() would persist it under the old version.
                with contextlib.suppress(Exception):
                    self.conn.rollback()
                logger.warning("FeedStore: migration to v%d failed", target, exc_info=True)
                return
            version = target

    def _feed_item_columns(self) -> set[str]:
        return {str(r[1]) for r in self.conn.execute("PRAGMA table_info(feed_items)")}

    def _alter_add_rank_why(self) -> None:
        self.conn.execute("ALTER TABLE feed_items ADD COLUMN rank_why TEXT")

    def _add_rank_why_column(self) -> None:
        """v2: add rank_why unless it is there already (the API and the cron may race)."""
        if "rank_why" in self._feed_item_columns():
            return
        try:
            self._alter_add_rank_why()
        except sqlite3.OperationalError as exc:
            if "duplicate column name" in str(exc) and "rank_why" in self._feed_item_columns():
                return
            raise

    def _backfill_plain_text(self) -> None:
        """Rewrite any title/snippet still holding markup or HTML entities."""
        rows = self.conn.execute(
            """SELECT id, title, snippet FROM feed_items
               WHERE title LIKE '%<%' OR title LIKE '%&%'
                  OR snippet LIKE '%<%' OR snippet LIKE '%&%'"""
        ).fetchall()
        updates: list[tuple[str, str | None, int]] = []
        for row in rows:
            stored_snippet = row["snippet"] or ""
            title = strip_html(row["title"])
            snippet = strip_html(stored_snippet)
            if title == row["title"] and snippet == stored_snippet:
                continue
            # Keep the original when stripping empties a field — markup-only
            # text is still better than a blank row, and these rewrites are
            # in place with no copy of the original to recover from.
            updates.append((title or row["title"], snippet or row["snippet"], row["id"]))
        if updates:
            self.conn.executemany(
                "UPDATE feed_items SET title = ?, snippet = ? WHERE id = ?", updates
            )
            logger.info("FeedStore: stripped markup from %d rows", len(updates))

    def add_items(self, items: list[FeedItem]) -> int:
        """Upsert items keyed on URL. Returns the count of rows newly inserted.

        A URL already stored has its score, freshness and text refreshed rather
        than ignored: the ranking formula has a 48-hour recency half-life, so a
        score frozen at first insert would let day-one items outrank fresh ones
        for the whole 30-day retention window. Engagement columns (shown_at,
        clicked_at) and the LLM summary are deliberately preserved.
        """
        if not items:
            return 0
        now = datetime.now(UTC).isoformat()
        before = self._count()
        columns = [
            "url",
            "source_label",
            "type",
            "title",
            "snippet",
            "published_at",
            "fetched_at",
            "score",
            "summary",
        ]
        refreshed = ["score", "fetched_at", "title", "snippet", "published_at"]
        rows = [
            [
                it.url,
                it.source_label,
                it.type,
                it.title,
                it.snippet,
                it.published_at,
                now,
                it.score,
                it.summary,
            ]
            for it in items
        ]
        # Degraded mode (a failed v2 migration) has no rank_why column; refreshes
        # keep working without it (spec 006 Decision 6).
        if self._has_rank_why:
            columns.append("rank_why")
            refreshed.append("rank_why")
            for row, it in zip(rows, items, strict=True):
                row.append(None if it.rank_why is None else json.dumps(it.rank_why))
        placeholders = ", ".join("?" for _ in columns)
        updates = ",\n                   ".join(f"{c} = excluded.{c}" for c in refreshed)
        self._run_many(
            f"""INSERT INTO feed_items ({", ".join(columns)})
               VALUES ({placeholders})
               ON CONFLICT(url) DO UPDATE SET
                   {updates}""",
            [tuple(row) for row in rows],
        )
        self.conn.commit()
        return self._count() - before

    def update_summaries(self, items: list[FeedItem]) -> None:
        """Write back the per-item take and final score for items that were summarized."""
        rows = [(it.summary, it.score, it.url) for it in items if it.summary is not None]
        if not rows:
            return
        self._run_many("UPDATE feed_items SET summary = ?, score = ? WHERE url = ?", rows)
        self.conn.commit()

    def replace_section_overviews(self, overviews: dict[str, str]) -> None:
        """Swap in this run's section overviews, keyed by item type.

        A full replace, not an upsert: an overview describes one refresh's
        stories, so a type that produced nothing today must not keep yesterday's
        paragraph sitting above today's headlines.
        """
        now = datetime.now(UTC).isoformat()
        self._run("DELETE FROM feed_section_overviews")
        if overviews:
            # OR REPLACE, not plain INSERT: `_run_many` reconnects and retries
            # once on a database error, and reconnecting rolls the DELETE back —
            # so the retry meets the rows it thought it had just removed.
            self._run_many(
                """INSERT OR REPLACE INTO feed_section_overviews
                   (type, overview, generated_at) VALUES (?, ?, ?)""",
                [(t, text, now) for t, text in overviews.items()],
            )
        self.conn.commit()

    def get_section_overviews(self) -> dict[str, str]:
        """Stored overviews by item type, e.g. {"ai": "...", "sports": "..."}."""
        rows = self._run("SELECT type, overview FROM feed_section_overviews").fetchall()
        return {str(row["type"]): str(row["overview"]) for row in rows}

    def _select_items(self, where: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        """feed_items rows joined with their vote and save state (spec 006 Decision 7).

        Each row also carries `vote` ("up" | "down" | None), `save_state`
        ("saved" | "failed" | "pending" | "none"), `wiki_path` and `save_error`.
        """
        rows = self._run(
            f"""SELECT fi.*,
                       t.value AS vote,
                       s.requested_at AS save_requested_at,
                       s.completed_at AS save_completed_at,
                       s.wiki_path AS wiki_path,
                       s.error AS save_error
                FROM feed_items fi
                LEFT JOIN feed_signals t ON t.item_url = fi.url AND t.channel = 'thumb'
                LEFT JOIN feed_saves s ON s.url = fi.url
                {where}""",
            params,
        ).fetchall()
        stale_before = (_now() - _SAVE_STALE_AFTER).isoformat()
        out = []
        for row in rows:
            item = dict(row)
            item["save_state"] = _save_state(item, stale_before)
            del item["save_requested_at"], item["save_completed_at"]
            out.append(item)
        return out

    def get_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        """Newest refresh first, best-scoring within it, with vote and save state.

        Ordering by score alone would let a high-scoring item from an earlier run
        outrank everything fetched since, turning the feed into a museum.
        """
        return self._select_items("ORDER BY fi.fetched_at DESC, fi.score DESC LIMIT ?", (limit,))

    def get_summarized_since(self, since_iso: str, limit: int = 50) -> list[dict[str, Any]]:
        """Summarized items from refreshes at or after `since_iso`.

        Used for the daily digest count, which must reflect *this* refresh — not
        an all-time top-N that would report the same numbers every morning.
        """
        rows = self._run(
            """SELECT * FROM feed_items
               WHERE summary IS NOT NULL AND fetched_at >= ?
               ORDER BY fetched_at DESC, score DESC LIMIT ?""",
            (since_iso, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def last_fetched_at(self) -> str | None:
        """ISO timestamp of the most recent refresh, or None if the store is empty."""
        row = self._run("SELECT MAX(fetched_at) AS ts FROM feed_items").fetchone()
        return str(row["ts"]) if row and row["ts"] else None

    def mark_shown(self, urls: list[str]) -> None:
        """Stamp first-seen time; a re-show keeps the original timestamp."""
        if not urls:
            return
        now = datetime.now(UTC).isoformat()
        self._run_many(
            "UPDATE feed_items SET shown_at = COALESCE(shown_at, ?) WHERE url = ?",
            [(now, url) for url in urls],
        )
        self.conn.commit()

    # --- Signals (spec 006) -----------------------------------------------------
    # Each write is one `with self.conn:` transaction and deliberately skips the
    # `_run` reconnect-and-retry: a reconnect would roll back half of a
    # multi-statement write and then replay only the rest.

    def get_item(self, item_id: int) -> dict[str, Any] | None:
        """The row for `item_id`, shaped like a `get_recent` row; None if the id is unknown."""
        rows = self._select_items("WHERE fi.id = ?", (item_id,))
        return rows[0] if rows else None

    def _snapshot_keywords(self, row: dict[str, Any]) -> list[str]:
        """The config keywords the item matched at rank time, from its rank_why.

        Empty for rows ranked before spec 006, malformed JSON, or degraded mode.
        Never reads the vault config.
        """
        raw = row.get("rank_why")
        if raw is None:
            logger.info("FeedStore: no rank_why for %s; snapshotting no keywords", row["url"])
            return []
        try:
            return [str(k["keyword"]) for k in json.loads(raw)["keywords"]]
        except (ValueError, TypeError, KeyError):
            logger.info("FeedStore: unreadable rank_why for %s; no keywords", row["url"])
            return []

    def _write_signal(
        self, row: dict[str, Any], channel: SignalChannel, value: SignalValue
    ) -> None:
        """Upsert one signal row inside the caller's transaction."""
        self.conn.execute(
            _UPSERT_SIGNAL,
            (
                row["url"],
                channel,
                value,
                row["source_label"],
                json.dumps(self._snapshot_keywords(row)),
                _now().isoformat(),
            ),
        )

    def set_vote(self, item_id: int, vote: Literal["up", "down", "none"]) -> bool:
        """Set or clear the thumb. False if the id is unknown.

        One transaction; raises sqlite3.Error on DB failure. "none" deletes only
        the thumb row and is a no-op when there is none.
        """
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
                self._write_signal(row, "thumb", vote)
        return True

    def record_signal(self, item_id: int, channel: SignalChannel, value: SignalValue) -> None:
        """Record one signal with the rank-time snapshot. An unknown id is a no-op."""
        row = self.get_item(item_id)
        if row is None:
            logger.info("FeedStore: no item %d for a %s signal", item_id, channel)
            return
        with self.conn:
            self._write_signal(row, channel, value)

    def mark_clicked(self, item_id: int) -> str | None:
        """Record a click. Returns the item's URL, or None if the id is unknown.

        The first click stamps clicked_at and writes the click signal, in one
        transaction; later clicks change nothing.
        """
        row = self.get_item(item_id)
        if row is None:
            return None
        with self.conn:
            self.conn.execute(
                "UPDATE feed_items SET clicked_at = COALESCE(clicked_at, ?) WHERE id = ?",
                (_now().isoformat(), item_id),
            )
            self._write_signal(row, "click", "click")
        return str(row["url"])

    # --- Save claims (spec 006 Decision 4) ---------------------------------------
    # Every lifecycle update is keyed on the claim token (its requested_at), so a
    # late callback from a superseded claim changes nothing.

    def claim_save(self, url: str, now_iso: str, page_exists: bool) -> SaveClaim:
        """Claim `url` for a save job with one conditional upsert; exclusive across connections.

        `page_exists` says whether a completed save's page is still in the vault.
        Raises sqlite3.Error on DB failure.
        """
        stale_before = (datetime.fromisoformat(now_iso) - _SAVE_STALE_AFTER).isoformat()
        with self.conn:
            cursor = self.conn.execute(_CLAIM_SAVE, (url, now_iso, stale_before, int(page_exists)))
            if cursor.rowcount == 1:
                return SaveClaim(ok=True, token=now_iso)
            row = self.conn.execute(
                "SELECT completed_at, wiki_path FROM feed_saves WHERE url = ?", (url,)
            ).fetchone()
        if row is not None and row["completed_at"] is not None:
            return SaveClaim(ok=False, token=None, reason="saved", wiki_path=row["wiki_path"])
        return SaveClaim(ok=False, token=None, reason="in_progress")

    def release_save(self, url: str, token: str) -> None:
        """Drop a claim whose job never started."""
        with self.conn:
            self.conn.execute(
                "DELETE FROM feed_saves WHERE url = ? AND requested_at = ?", (url, token)
            )

    def complete_save(self, url: str, token: str, wiki_path: str) -> None:
        """Mark the claim saved at the vault-relative `wiki_path`."""
        with self.conn:
            self.conn.execute(
                """UPDATE feed_saves SET completed_at = ?, wiki_path = ?, error = NULL
                   WHERE url = ? AND requested_at = ?""",
                (_now().isoformat(), wiki_path, url, token),
            )

    def fail_save(self, url: str, token: str, error: str) -> None:
        """Record the job's error on the claim; it becomes retryable."""
        with self.conn:
            self.conn.execute(
                "UPDATE feed_saves SET error = ? WHERE url = ? AND requested_at = ?",
                (error, url, token),
            )

    def prune_old(self, days: int = 30) -> int:
        """Delete items fetched more than `days` ago. Returns the number removed."""
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        cursor = self._run("DELETE FROM feed_items WHERE fetched_at < ?", (cutoff,))
        self.conn.commit()
        return cursor.rowcount

    def close(self) -> None:
        """Always called from a finally — must never mask the original exception."""
        if self._conn is not None:
            with contextlib.suppress(Exception):
                self._conn.close()
            self._conn = None
