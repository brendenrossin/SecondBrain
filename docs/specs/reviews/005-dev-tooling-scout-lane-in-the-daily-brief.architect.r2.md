---
spec: 005-dev-tooling-scout-lane-in-the-daily-brief.md
spec_version: 0.2.0
reviewer: architect
round: 2
verdict: approve with changes
date: '2026-11-22'
---
## Architect review — 005
Verdict: approve with changes

- [x] **SHOULD** `record_triage_attempt`'s "one commit" promise isn't safe on the shared connection. §10 step 8 runs the tooling lane on the already-open `FeedStore`, and step 9 then runs `prune_old` on that same connection. If `record_triage_attempt`'s `commit()` raises (for example `SQLITE_BUSY` while the API process holds the lock), the half-written transaction stays pending on the connection. `prune_old`'s own `commit()` then saves it anyway. `_migrate`'s comment in `src/secondbrain/stores/feed.py:125-128` describes exactly this hazard. There's a second gap: `_run_many` reconnects and retries on a `DatabaseError` (`stores/feed.py:60-68`). If the write uses two `executemany` calls (selected rows, then already-using skips) and the second one reconnects, the first is silently rolled back, the retry writes only the skips, and that partial result gets committed. The Storage scenario only checks a store that is reopened after the error, so it would pass while the real pipeline breaks the rule. — Fix: say `record_triage_attempt` uses `self.conn` directly, not the retrying `_run*` helpers, and calls `rollback()` on any exception before re-raising. Add a pipeline-level scenario: the commit raises, `prune_old` still runs, and no selected row has `triaged_at` or `shown_at` set. — resolved: v0.3.0 — §9 record_triage_attempt uses BEGIN IMMEDIATE … COMMIT on self.conn (never the reconnecting _run* helpers), rolls back and re-raises; trigger-based 'mid-batch writes nothing' + pipeline-level 'reported and the prune still runs' scenarios

- [x] **SHOULD** The pinned model ID breaks cost tracking. `calculate_cost` looks up the exact model string in `PRICING` (`src/secondbrain/stores/usage.py:14-18, 33-42`), and only `claude-haiku-4-5` is listed. With `feed_tooling_model = "claude-haiku-4-5-20251001"`, every triage row is recorded at $0.00 and logs an "Unknown model" warning on every call. §14's cost claims and the eval's "cost per run" then can't be checked from `usage.db`. — Fix: add the dated snapshot to `PRICING`, or have the lookup fall back by stripping a `-YYYYMMDD` suffix. Add `src/secondbrain/stores/usage.py` to Files and add a scenario: "a triage usage row has non-zero cost_usd". — resolved: v0.3.0 — calculate_cost falls back from a -YYYYMMDD snapshot to its family; stores/usage.py + tests/test_usage_store.py in Files; 'a dated model ID is costed' + cost_usd > 0 in the valid-reply scenario

- [x] **SHOULD** As specified, the brief will still make two `/feed` requests. `FeedBlock` fetches for itself whenever `data` is undefined (`frontend/src/components/feed/FeedBlock.tsx:106-119`). If `MorningBriefing` renders `<FeedBlock data={feed ?? undefined} />` before its own `getFeed()` resolves, or after that call fails, `FeedBlock` sends a second request. The design says `FeedBlock` "already supports an optional data prop", but that prop only prevents a fetch when a value is actually passed. — Fix: state that `MorningBriefing` keeps its own feed state, mounts `FeedBlock` and `ToolingBlock` only after the feed fetch resolves, and renders neither if it fails. Also state that a failed feed fetch never touches the briefing's own error state. The alternative is to add a "controlled" mode to `FeedBlock` that never self-fetches. — resolved: v0.3.0 — §13 MorningBriefing keeps its own feed state, mounts FeedBlock + ToolingBlock only after getFeed() resolves, neither on failure, never touches the briefing error state; browser check covers the /feed failure

- [x] **SHOULD** `PROMPT_HASH` doesn't cover the whole prompt. It hashes the system prompt plus `TRIAGE_TOOL`, but the user message from `build_triage_prompt` is also prompt: the profile block layout, the fence wording, the item line format and the excerpt placement. A change there changes model behaviour without changing the hash, which undercuts §6's "a prompt or schema change can't ship without an eval re-run". — Fix: add a `PROMPT_TEMPLATE_VERSION` constant, or the `build_triage_prompt` output for a fixed fixture item, profile and nonce, to the hash input. State what is deliberately left out (parser and normalisation changes), so the guarantee is stated exactly. — resolved: v0.3.0 — §6 PROMPT_HASH now covers the system prompt, tool schema, golden rendered user prompt (GOLDEN_ITEMS/GOLDEN_PROFILE, nonce 0×16) and CALL_PARAMS; normalisation deliberately excluded; golden-prompt + 'changed template changes the hash' scenarios; runtime eval_drift WARNING + eval_pass:false covers .env model overrides

- [x] **SHOULD** §2's two lane rules have no defined order or precedence when both apply. Take URL V, already stored as `tooling`, returned in one run by both an ai source and a tooling source. "Within one run, core wins" drops the tooling copy. "Across runs, the stored type wins" then moves the core copy to tooling. The diagram lists "dedup each lane · drop tooling URLs already in core · retype", so the retyped copy joins its lane *after* that lane was deduped. Whether a duplicate can enter a lane depends on an order nobody has written down. — Fix: give the order as numbered steps. Suggested: (1) look up `types_for_urls` and retype by stored type; (2) for URLs not yet stored, apply "core wins"; (3) split; (4) dedup each lane. Add a scenario for the stored-as-tooling, returned-by-both-lanes case that asserts exactly one copy, in the tooling lane. — resolved: v0.3.0 — §2 rewritten as six numbered steps (core → carry (flag on) → core lane → tooling fetch/dedup → core wins in-run → stored type wins); scenario 'a URL stored as tooling returned by both lanes is carried once'

- [x] **NIT** A GitHub item retyped into the core lane changes the existing AI row. It brings `stars` (so `star_factor` up to 2x in `select_top_n`) and `published_at=None`. Because `add_items`' ON CONFLICT updates `title`, `snippet` and `published_at` (`stores/feed.py:174-179`), the AI row's Hacker News title is overwritten with `owner/name — description` and its date is nulled. Either say this is accepted, or clear `stars` (and keep the stored text) when an item is retyped into core. — resolved: v0.3.0 — §2 nothing is ever carried into core, so no stars or repo title land on an AI row

- [x] **NIT** It isn't stated whether already-using skips are written when nothing is left to triage (every candidate matched `already_using`, so the "0 triaged" path is taken). Say that `record_triage_attempt` still runs with `selected_urls=[]` in that case. — resolved: v0.3.0 — §4/§9 already-using skips are written even when nothing else is selected; scenario 'already-used skips are written when nothing else is selected'

- [x] **NIT** GitHub being slow has no total time limit. Up to 5 search calls plus `feed_tooling_top_n` (≤15) README calls run one after another, each allowed 5s to connect and 15s to read. That's a worst case of about 6–7 minutes inside the daily sync. It's acceptable for a cron job, but a one-line lane deadline, or stopping README fetches after the first timeout, would bound it. — resolved: v0.3.0 — §5 README fetches stop after the first timeout; scenario 'a README timeout stops further README fetches'

- [x] **NIT** ADR-007, ADR-008 and ADR-009 are cited, but none of them exist in the repo. If they live in the vault through `note_write`, give their paths so the next reviewer can find them. — resolved: v0.3.0 — the header lists the vault paths of ADR-007/008/009

Decisions worth an ADR: none new. The three named in round 1 are covered by the cited ADR-007 (lane as a source type on a shared table), ADR-008 (opaque `triage_json`) and ADR-009 (the profile as new outbound data), provided those notes actually exist.

Files read:
- `/Users/brentrossin/code/second-brain/docs/specs/005-dev-tooling-scout-lane-in-the-daily-brief.md`
- `/Users/brentrossin/code/second-brain/docs/specs/reviews/005-dev-tooling-scout-lane-in-the-daily-brief.architect.r1.md`
- `/Users/brentrossin/code/second-brain/src/secondbrain/feed/pipeline.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/feed/rank.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/feed/fetch.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/feed/config.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/feed/models.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/feed/summarize.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/stores/feed.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/stores/usage.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/config.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/api/feed.py`
- `/Users/brentrossin/code/second-brain/src/secondbrain/api/briefing.py`
- `/Users/brentrossin/code/second-brain/frontend/src/components/feed/FeedBlock.tsx`
- `/Users/brentrossin/code/second-brain/frontend/src/components/briefing/MorningBriefing.tsx`
- `/Users/brentrossin/code/second-brain/frontend/src/app/(dashboard)/feed/page.tsx`
