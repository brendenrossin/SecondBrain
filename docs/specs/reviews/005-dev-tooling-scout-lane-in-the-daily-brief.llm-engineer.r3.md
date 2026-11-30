---
spec: 005-dev-tooling-scout-lane-in-the-daily-brief.md
spec_version: 0.3.0
reviewer: llm-engineer
round: 3
verdict: approve with changes
date: '2026-11-22'
---
## LLM review — 005 (r3, spec v0.3.0)
Verdict: approve with changes

The v0.3.0 fixes for all round-2 items hold up against the code. One problem is left at BLOCKER level, in the name-echo check that v0.3.0 added.

- [x] **BLOCKER** The name-echo check passes anything when a name is empty or very short. §6 says the names "match if either contains the other", after `norm`. The empty string is contained in every string. §7 also turns any non-string text field into `""`, and the tool isn't in strict mode, so a missing or blank `name` comes through as `""`. An `""` name therefore counts as a match for every item. The same happens when `product_name` itself is empty: a title made only of a `Show HN:` prefix, or a cut at a leading `: ` or ` (`. Short names have a milder version of the same problem: a repo named `r`, `ai` or `mcp` is contained in many other names. The result is that a shifted or skipped-index reply with blank or generic names gets outcome `ok`. The explainers land on the wrong rows, those rows settle (`bucket` set), and they are never retried. That is the failure this guard was added to stop, and nothing else catches it at runtime. — **Fix:** treat an empty `norm(name)` or empty `norm(product_name)` as a mismatch. Allow the containment match only when the shorter side is at least 3 characters; below that, require exact equality. Add two `parse_triage_tool_input` scenarios: — resolved: v0.4.0 — §6 name echo: an empty name or empty product_name is always a mismatch; containment only when the shorter side is ≥ 3 chars, else exact equality; scenarios 'empty names never match', 'an empty product name never matches', 'short names need an exact match', 'a shifted reply with real names fails the call'. Also took both non-blocking notes: top_n/readme_chars are in the passing record and eval_drift; the hash covers clean_readme(GOLDEN_README) instead of a hand-bumped version
  - "8 items, picks i=1..8 with `name: ""`": outcome `content_failure`, and no pick is attached.
  - "an item whose product_name is `r`, and a pick for it named `orchestrator`": mismatched is 1.

No other BLOCKERs. I checked these and they are sound:
- **Prompt hash:** it covers the rendered golden prompt, the tool schema and the call parameters, and the runtime drift warning picks up a `.env` model override or a profile edit.
- **Retry accounting:** transport failures and content failures are counted separately.
- **Cost fallback:** `stores/usage.py` `PRICING` is keyed on `claude-haiku-4-5` only, so the planned `-YYYYMMDD` fallback is the right fix.
- **Store writes:** the transaction boundary on the triage write is correct.
- **Eval:** the thresholds and the gate commands hang together.

Not raised as blockers in this late round, for your judgement:
- `feed_tooling_top_n` and `feed_tooling_readme_chars` can be overridden in `.env`, but neither the hash nor `eval_drift` covers them. Both change what the model sees: batch size affects neighbour steering and latency, and the README cap changes how much item text goes in.
- `CLEAN_README_VERSION` only works if someone remembers to bump it by hand. Hashing `clean_readme` run on a golden README would catch a change automatically.

Eval cases I'd add:
- A stubbed reply with `name: ""` on every pick. Expected: `content_failure`, nothing attached.
- A stubbed reply that skips one index (i=1..7 hold the content of items 2..8) with real names. Expected: mismatched is 7, outcome `content_failure`.
- An item whose product name is 2 characters, paired with a pick whose name contains those 2 characters. Expected: mismatch.
- A live run with `feed_tooling_readme_chars=4000` on the injection cases. Expected: still `skip` in 3/3 runs. This checks the eval's result still holds at the largest README cap.

Files read:
- /Users/brentrossin/code/second-brain/docs/specs/005-dev-tooling-scout-lane-in-the-daily-brief.md
- /Users/brentrossin/code/second-brain/docs/specs/reviews/005-dev-tooling-scout-lane-in-the-daily-brief.llm-engineer.r2.md
- /Users/brentrossin/code/second-brain/src/secondbrain/stores/usage.py (grep)
- /Users/brentrossin/code/second-brain/src/secondbrain/feed/summarize.py (grep)
