---
spec: 005-dev-tooling-scout-lane-in-the-daily-brief.md
spec_version: 0.3.0
reviewer: skeptic
round: 3
verdict: approve with changes
date: '2026-11-22'
---
## Skeptic review — 005 (Dev-tooling scout lane in the daily brief), round 3 (spec v0.3.0)
Verdict: approve with changes

As asked, this round reports BLOCKERs only. All round-2 items are fixed in the text, and the eval-profile BLOCKER is fixed properly. I found two new BLOCKERs. Both are in the interaction between the new rules and existing store behaviour, and the scenarios as written would pass either way.

Unstated assumptions:
1. Retry candidates and the fresh ranked list never contain the same URL. This isn't written down, and in practice it's false. See BLOCKER 1.
2. A row's `type` is the lane it shows up in, whatever the flag says. Not written down. Two things in the code make it matter. `add_items` never updates `type` on conflict (`/Users/brentrossin/code/second-brain/src/secondbrain/stores/feed.py`, lines 174-179). And the read path groups rows by the stored `type` (`/Users/brentrossin/code/second-brain/src/secondbrain/api/feed.py`, lines 77-86). See BLOCKER 2.

- [x] **BLOCKER** Retry items can also be selected as fresh in the same refresh. §9 and `select_tooling(ranked, retry, n, min_github)` fill the first slots from `get_retry_candidates`, which loads items from the store "whether or not a source returned them again". The only thing that removes items from `ranked` is the settled filter (§4). But a retry candidate is unsettled by definition (bucket NULL, attempts < 2, shown < 72h). So whenever a source returns it again, it is also in `ranked`. That is the normal case: GitHub's `sort=stars` search returns the same repos every day. Its stored raw URL can also differ from the newly fetched copy (`/` or `utm_` variants), so even a raw-URL dedup wouldn't catch it. — Why it matters: on a real retry day, the same item goes out in a retry batch and again in the fresh batch. The cost is a double charge, two README fetches, and a fresh slot taken from a new item. `record_triage_attempt` runs twice, so `triage_attempts` goes up by 2 in one refresh. Two content failures in that one refresh settle the item, which defeats the point of half-size retry batches. The retry scenarios all avoid this: "content failure… retries them in half batches" uses "new fresh items", and "the tooling lane triages" has "no retry candidates". So the build can be wrong and the suite still green. Two engineers would build this two ways. — Fix: in §9 / `select_tooling`, say that fresh candidates whose `normalize_url` matches a retry candidate's are dropped before selection. Say whether the retry copy or the newly fetched copy (fresher stars and snippet) goes into the retry batch. Add a scenario: a retry candidate returned again by its source is sent exactly once, and `triage_attempts` rises by 1. — resolved: v0.4.0 — §9 + select_tooling: fresh candidates matching a retry candidate by normalize_url are removed; the fresh copy (newer snippet/stars) goes in the retry batch with the stored row_id/raw URL; §2 step 7 rewrites tooling URLs to the stored raw URL so variants upsert onto one row; scenarios 'a retry item returned again by its source is sent once', 'select_tooling never returns a URL twice', 'a URL variant upserts onto the existing row'

- [x] **BLOCKER** The Undo claim "FEED-1 behaves exactly as it does today, including for URLs once stored as tooling" doesn't hold, and the flag-off scenario only checks half of it. With the flag off, an AI source returns URL V, which is stored as `tooling`. V is summarized (§2), but `add_items` leaves the row's `type` as `tooling`, so `update_summaries` and `mark_shown` write to a tooling row. On the read path, §12 says `GET /api/v1/feed` "excludes tooling from `items` in SQL", without saying whether that depends on the flag. If the exclusion always applies, V is paid for, takes one of FEED-1's `top_n` slots, and never shows up. If it applies only with the flag on, V shows up under a "tooling" section in the AI feed, and `feed_counts` gains a `tooling` key. Neither matches FEED-1 today. This is the Undo path, the one case where the guarantee matters. The scenario "a URL stored as tooling is summarized as core when the flag is off" only asserts that `summarize_items` receives V, so it passes on a build that hides V. — Why it matters: the build goes against its own stated rollback guarantee, the "exactly FEED-1" check can't catch it, and an engineer has to guess what the read path does. — Fix: pick one behaviour and write it down. Option (a): with the flag off, the core lane drops stored-tooling URLs before ranking. That's the cleanest "nothing tooling leaks", but it changes the Undo wording to "tooling-owned URLs stay hidden". Option (b): `get_recent` excludes tooling only when the flag is on, and the Undo text accepts that V appears under its stored type. Then extend the scenario to assert what `GET /api/v1/feed` and `feed_counts` return for V. — resolved: v0.4.0 — §2 step 2 chose option (a): a URL stored as tooling always leaves the core lane, flag on or off (nothing is summarized onto a tooling row); §12 get_recent always excludes tooling in SQL; _feed_counts ignores tooling rows; Undo and Non-Goals reworded; scenarios 'stays out of the AI feed when the flag is off', 'with no tooling rows the flag-off pipeline matches FEED-1', 'old tooling rows stay hidden', and the extended stale-summary scenario

Cheaper alternative considered: none better within the scope you set. Both fixes are a sentence of spec and one scenario each.

What I checked:
- the whole spec v0.3.0;
- the round-2 skeptic review: every item it marks resolved is present;
- `/Users/brentrossin/code/second-brain/src/secondbrain/feed/pipeline.py`;
- `/Users/brentrossin/code/second-brain/src/secondbrain/feed/rank.py` (`dedup_items`, `select_top_n`, `normalize_url`);
- in `/Users/brentrossin/code/second-brain/src/secondbrain/stores/feed.py`: the `add_items` upsert set, `update_summaries`, `mark_shown`, `get_recent`, `prune_old` and `_migrate`;
- the type grouping in `/Users/brentrossin/code/second-brain/src/secondbrain/api/feed.py`;
- the only caller of `run_feed_pipeline`, which is `daily_sync`. The worst-case lane time of about 3 calls × 160 s × 2 attempts is acceptable for an hourly job.

I also checked these and found nothing at BLOCKER level:
- carry versus `add_items`: the type is preserved, so carried items stay tooling;
- the settle and retry state machine across ok, omitted, content and transport outcomes;
- the hash coverage;
- the migration ladder.
