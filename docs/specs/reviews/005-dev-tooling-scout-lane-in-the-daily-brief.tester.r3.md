---
spec: 005-dev-tooling-scout-lane-in-the-daily-brief.md
spec_version: 0.3.0
reviewer: tester
round: 3
verdict: approve with changes
date: '2026-11-22'
---
## Tester review — 005 (v0.3.0, round 3)
Verdict: approve with changes

Coverage: 7 goals, about 130 scenarios, uncovered goals: none. G5 (UI) is covered only by the manual browser check. That is acceptable because the frontend has no test runner.

All round-2 findings are resolved in v0.3.0. Two new blockers, both found by checking the scenarios against the current store code:

- [x] **BLOCKER** Retry items and fresh items can overlap, and no scenario covers it. §4 says a still-listed repo "sits in a source for weeks", so a retry candidate will usually come back from its source in the same refresh. An unsettled row (bucket NULL, triaged_at set, attempts < 2, shown < 72h) is not dropped by suppression, so it reaches `ranked` as a fresh item too. `select_tooling(ranked, retry, n, min_github)` never says retry URLs are removed from `ranked`. The URL comparison also has to use `normalize_url`: `feed_items` is UNIQUE on the raw URL (`stores/feed.py:79`), so a refetch with a different raw form, such as a trailing `/` or a `?utm_source` tag, gets a second row with its own retry and fresh identity. — resolved: v0.4.0 — §9 + select_tooling: fresh candidates matching a retry candidate by normalize_url are removed; the fresh copy (newer snippet/stars) goes in the retry batch with the stored row_id/raw URL; §2 step 7 rewrites tooling URLs to the stored raw URL so variants upsert onto one row; scenarios 'a retry item returned again by its source is sent once', 'select_tooling never returns a URL twice', 'a URL variant upserts onto the existing row'
  - **Broken implementation that passes every scenario:** `select_tooling` returns the same URL in both `retry_selected` and `fresh_selected`. The item is then sent in a retry batch and in the fresh batch, billed twice, and the two calls can write different buckets. `record_triage_attempt` runs twice, so `triage_attempts` goes up by 2 in one refresh, and one content failure plus one ok, or two content failures in a single refresh, settles the item. "Retry items take the first slots" uses disjoint sets. In "A content failure … retries them in half batches", the second run's source returns only "new fresh items", so the overlap never happens.
  - **Scenario to add:** `test_retry_item_returned_again_by_its_source_is_sent_once`. Given 3 retry candidates whose URLs, one of them with `?utm_source=hn` added, are also returned by a github source this run, plus 6 other fresh items, top_n 8. Then `retry_selected` has the 3 items and `fresh_selected` has 5 items, none of them among the 3 by normalized URL. `triage_tooling` sees each URL exactly once across all calls, each of the 3 rows ends with `triage_attempts` up by exactly 1, and `feed_items` gains no second row for the utm variant. Also add the pure version to `test_rank.py`.

- [x] **BLOCKER** The flag-off path for a URL stored as tooling is only tested on its input, and the current code makes the Undo promise false. `add_items` never updates `type` on conflict (`stores/feed.py:174-179`). So when the flag is off and an AI source returns V, which is stored as `tooling`, V is summarized and billed but its row keeps `type = 'tooling'` and gets a `summary`. What happens next depends on choices the spec doesn't make: — resolved: v0.4.0 — §2 step 2 chose option (a): a URL stored as tooling always leaves the core lane, flag on or off (nothing is summarized onto a tooling row); §12 get_recent always excludes tooling in SQL; _feed_counts ignores tooling rows; Undo and Non-Goals reworded; scenarios 'stays out of the AI feed when the flag is off', 'with no tooling rows the flag-off pipeline matches FEED-1', 'old tooling rows stay hidden', and the extended stale-summary scenario
  - **If §12's SQL exclusion is unconditional:** V is excluded from `items`, so the summary is paid for and never shown.
  - **If the exclusion only applies with the flag on:** `_to_sections` (`api/feed.py:79-87`) builds a "TOOLING" section from it, and every old unsummarized tooling row also comes back into `items`.
  - **Either way:** `_feed_counts` groups `get_summarized_since` by row `type` (`api/briefing.py:68-69`), so `feed_counts` gets a `"tooling"` key, and the digest shows it in the "other" segment and adds it to `count`. That stale summary still counts after the flag is turned back on, which breaks "never shows up in `feed_counts`".
  - **Broken implementation that passes:** any of the three above. "A URL stored as tooling is summarized as core when the flag is off" asserts only that V reaches `summarize_items` and that `stored_types` isn't called. "A URL stored as tooling never gets a FEED-1 summary" seeds a row with no stale summary.
  - **Fix, then scenarios.** Pin one rule. Either the core `add_items` / `update_summaries` path rewrites `type` to the item's lane, or flag-off core runs skip URLs already stored as tooling. Then add:
    - `test_flag_off_tooling_url_is_visible_as_ai`: flag off, V stored as tooling, an ai source returns V. After the run, GET /api/v1/feed shows V in `items` and in the AI section, no section has heading "TOOLING", and `feed_counts` has no `"tooling"` key.
    - `test_flag_off_feed_hides_old_unsummarized_tooling_rows`: flag off with 5 tooling rows left from an earlier flag-on period. They appear in neither `items` nor `sections`. This pins whether the §12 exclusion depends on the flag.
    - Extend "A URL stored as tooling never gets a FEED-1 summary": V also carries a stale `summary` with `fetched_at` today, and `feed_counts` still has no `"tooling"` key.

No other blockers.

Files read:
- /Users/brentrossin/code/second-brain/docs/specs/005-dev-tooling-scout-lane-in-the-daily-brief.md
- /Users/brentrossin/code/second-brain/docs/specs/reviews/005-dev-tooling-scout-lane-in-the-daily-brief.tester.r2.md
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/pipeline.py
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/rank.py
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/fetch.py
- /Users/brentrossin/code/second-brain/src/secondbrain/stores/feed.py
- /Users/brentrossin/code/second-brain/src/secondbrain/api/feed.py
- /Users/brentrossin/code/second-brain/src/secondbrain/api/briefing.py (grep: `_feed_counts`, `_build_digest`)
