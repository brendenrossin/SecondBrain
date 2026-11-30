# FEED-2 optimization backlog

Deferred from the tri-review of `feat/006-feed-2-slice-1` (specs 006 + 009), 2026-11-29.
Fixed in that branch: CSRF on save/click/vote, pending-save polling, poll cap and timer
cleanup, strong task refs, overlapping-vote ordering, NAT64/IPv4-compatible SSRF forms,
malformed redirect Location, subtitle-block logging, release-failure masking, empty job error.

| # | Sev | Source | Where | Item | Suggested fix |
|---|---|---|---|---|---|
| 1 | Low | Architect, Security | `stores/feed.py` `_SAVE_STALE_AFTER` | A job running past 15 min can be re-claimed, so two jobs (and two LLM bills) run for one URL; both may write a page | Bound the ingestion task with `asyncio.wait_for` derived from the same constant, or refuse a reclaim while the claim's job is still live in `_jobs` |
| 2 | Low | Security | `ingestion/fetcher.py` `_safe_get` | Whole body read into memory before the size cap; 30 s timeout is per read, not total (pre-dates this branch) | `httpx.stream` with a running byte count and an overall deadline |
| 3 | Low | Security | `api/feed.py` `_store_write`; `save_error` | Raw sqlite / exception text returned to the client | Generic detail; keep `exc` in logs |
| 4 | Low | Architect | `api/feed.py` save | 4 `FeedStore` opens per save (each runs `_init_schema`); `_page_exists` stats the vault on the event loop | One `to_thread` hop for get_item + page check + claim; per-process "schema ready" flag |
| 5 | Low | Architect | `api/wiki.py` `_evict_stale_jobs` | The 100-job hard cap can evict running jobs (the UI now falls back to the feed, so it's cosmetic) | Evict finished jobs only; 503 when full of running ones |
| 6 | Low | Quality | `stores/feed.py` `_save_state` | Returns `str` where the model expects the `FeedSaveState` literal | Return the Literal type |
| 7 | Low | Quality | `feed/models.py` `rank_why` | Stored contract typed `dict[str, Any]`, parsed by two readers | `TypedDict`, or build via `FeedWhy(...).model_dump()` and parse with `FeedWhy` |
| 8 | Low | Architect | `stores/feed.py` `get_recent` | `ORDER BY fetched_at DESC, score DESC` sorts ties in a temp B-tree | v3 index on `(fetched_at DESC, score DESC)` if the table grows |
| 9 | Low | Quality | `tests/unit/feed/test_store_feed.py` | Concurrency test doesn't cover the "completed save whose page is gone" claim branch | Add the fourth branch to the concurrency test |
