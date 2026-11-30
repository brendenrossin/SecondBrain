---
spec: 005-dev-tooling-scout-lane-in-the-daily-brief.md
spec_version: 0.3.0
reviewer: architect
round: 3
verdict: approve with changes
date: '2026-11-22'
---
## Architect review — 005
Verdict: approve with changes

- [x] **BLOCKER** Retry candidates and this run's fresh candidates are never deduped against each other, so in the most common retry case the same item gets triaged twice in one refresh. — resolved: v0.4.0 — §9 + select_tooling: fresh candidates matching a retry candidate by normalize_url are removed; the fresh copy (newer snippet/stars) goes in the retry batch with the stored row_id/raw URL; §2 step 7 rewrites tooling URLs to the stored raw URL so variants upsert onto one row; scenarios 'a retry item returned again by its source is sent once', 'select_tooling never returns a URL twice', 'a URL variant upserts onto the existing row'
  - **Where the spec leaves it open.** §9 step 1 loads retry rows "whether or not a source returned them again this run". The only filter applied to fresh candidates before `select_tooling` is the settled check (§4). A row with `bucket` NULL, `triaged_at` set and `triage_attempts < 2` is unsettled by definition, so it stays in the fresh ranked list as well. The `select_tooling(ranked, retry, n, min_github)` contract says nothing about removing retry URLs from `ranked`. The scenario "retry items take the first slots" uses separate sets, so it would pass anyway.
  - **Why it's the common case.** GitHub search results stay listed for weeks (§4 says so), so a repo that had a content failure yesterday is usually returned by its source again today.
  - **What goes wrong:**
    - The item goes into a retry half-batch and also into the fresh batch, so it is billed twice.
    - It gets `triage_attempts += 2` in one run, so one bad day settles it. That breaks the promise that retries happen at the next refresh.
    - A poison item lands in the full fresh batch too, which defeats the point of the half-size retry batches.
    - It takes two of the `top_n` slots, and `record_triage_attempt` can write two different outcomes to one row within a run.
  - **Raw vs normalized URLs make it worse.** `feed_items.url` is UNIQUE on the raw URL (`src/secondbrain/stores/feed.py:79`), and `add_items` upserts by raw URL. The lane compares by `normalize_url`. So when the stored retry row is `https://github.com/o/r` and today only the HN copy `https://github.com/o/r/` comes back, `add_items` inserts a second row. One item then sits in two rows, and both get triaged.
  - **Fix:**
    - In the lane, before `select_tooling`, drop from the fresh ranked list any item whose `normalize_url` is in the set of retry-candidate URLs. Or state that `select_tooling` does this, and keep each item's stored `row_id`/raw URL as the key `record_triage_attempt` writes against.
    - Add a Pipeline scenario: a content-failed github repo is returned by its source again at the next refresh. Assert it is sent exactly once, in a `retry` batch, and ends that run with `triage_attempts` 2 and a single row.

Decisions worth an ADR: none new. ADR-007/008/009 already cover the lane-as-source-type, the stored `triage_json` and the outbound profile.

This is the only blocker I found. The four round-2 SHOULDs are fixed in v0.3.0, and I traced each fix against the code: the transaction on `self.conn` with rollback, the dated-ID cost fallback, the single `/feed` fetch, and the full-coverage `PROMPT_HASH` with numbered lane steps. I did not edit any files.

Files read:
- /Users/brentrossin/code/second-brain/docs/specs/005-dev-tooling-scout-lane-in-the-daily-brief.md
- /Users/brentrossin/code/second-brain/docs/specs/reviews/005-dev-tooling-scout-lane-in-the-daily-brief.architect.r2.md
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/pipeline.py
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/rank.py
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/models.py
- /Users/brentrossin/code/second-brain/src/secondbrain/stores/feed.py
