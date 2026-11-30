---
spec: 010-radar-page-and-brief-line-feed-6.md
spec_version: 0.2.0
reviewer: skeptic
round: 2
verdict: approve with changes
date: '2026-11-29'
---
## Skeptic review — 010 (Radar page and brief line, FEED-6)
Verdict: approve with changes

The overall approach holds up: a proxy-only window, off by default, status checked before body, and a state shown instead of a 5xx. I checked the spec against SecondBrain's `config.py`, `api/briefing.py`, `api/dependencies.py`, `models.py`, `main.py`, `tests/conftest.py`, `MorningBriefing.tsx`, `Sidebar.tsx` and `MobileNav.tsx`, and against Radar's `api.py`, `api_models.py`, `store.py`, `pipeline.py`, `resolve.py`, `mcp_server.parse_since`, `docs/api/v1.schema.json` and `launchd/com.radar.daily.plist`. The one blocker is the brief window's central claim, which doesn't hold while a Radar run is in progress.

Unstated assumptions:
1. The brief and the iOS digest Shortcut are read after Radar's 06:30 daily run has finished (all stages). Not written down anywhere. launchd runs a missed job when the Mac wakes, so "the run is happening while I open the brief" is a normal morning, not an edge case.
2. Radar writes a `runs` row only when a stage finishes (`pipeline.record_run`, called after the stage function returns). So `stages.fetch.last_run_at` moves once fetch is done, while resolve, enrich and maturity are still to come. The spec's window reasoning (§6 step 3) depends on this but never says it.
3. `last_run_at` is timezone-aware UTC with microseconds, and §5's `%Y-%m-%dT%H:%M:%SZ` formatting is applied after converting to UTC. Not written down. A literal `Z` on a non-UTC datetime would shift the window silently.
4. The 7-day "This week" is a rolling window, not Radar's ISO-week digest window. Not stated; the label suggests otherwise.
5. Radar cursors are keyset `(sort_ts, id)` and never go stale. A 400 with a cursor means a malformed cursor. The spec assumes otherwise (the "stale cursor" naming).
6. `untrusted.sightings[i]` lines up with `sightings[i]` because both come from the same `latest` query (`seen_at DESC, id DESC`). This is true today in `store.tool_detail`, but the spec only says "as Radar builds it". It is an undocumented Radar invariant, not part of the v1 schema.
7. `dependencies.get_settings` is `lru_cache`d for the whole test session. The autouse `setenv` only works because nothing constructs those cached settings before the first test. Not written down; it breaks the moment any module calls `get_settings()` at import time.

- [x] **BLOCKER** The brief window over- and under-counts while a Radar run is in progress — §6 claims "never counts one run's changes twice, and each run's changes notify once", and the digest claim in Risks rests on it. — resolved: the line needs a complete run (maturity.last_run_at >= fetch.last_run_at), otherwise (None, 0); 'a run in progress shows no line' scenario added; and per Brent, Radar no longer raises the digest count, so a partial or repeated line can't push (v0.3.0 Design §6)
  - **Why it matters.** Today's fetch row appears when fetch finishes. Resolve, enrich and maturity then add events for minutes afterwards (enrich makes GitHub calls). A brief or digest pulled in that gap gets a partial count. That is the only notification for the run, and the complete count reaches the next brief only by chance.
  - **The other gap.** While fetch itself is running, the anchor is still yesterday's run, so yesterday's changes are counted again.
  - **Why it's likely.** With a sleeping laptop and a launchd catch-up on wake, this lines up with the morning open.
  - **Suggested fix.** Define "run complete" as the maturity stage's (or the last daily stage's) `last_run_at` being `>=` the fetch `last_run_at`. While a run is incomplete, either return `(None, 0)` or anchor on the previous complete run. Add a scenario where fetch is newer than maturity.
- [ ] **SHOULD** It's unclear whether `radar_summary` checks `settings.radar_enabled` itself or leaves that to the client — two engineers will build this differently, and one version breaks the spec's own tests.
  - **The conflict.** The autouse fixture forces `radar_enabled=false` in the cached settings. "The briefing carries the line" patches only `make_client`. If `radar_summary` short-circuits on settings, that scenario fails. If it doesn't, "Radar disabled makes no call" depends on `make_client` reading the flag.
  - **Fix.** State that `radar_summary` never reads `radar_enabled`; the client owns the disabled check (state 1). Say how the "disabled" briefing scenario injects its recording transport.
- [ ] **SHOULD** The 60-second module cache in `briefing.py` (`_cache`) interacts with the briefing scenarios.
  - "Every non-radar field equals the same briefing built with radar_enabled false" passes trivially if the second build returns the first build's cached result.
  - Fix: require every Radar briefing test to patch `_cache`, as `tests/test_briefing_api.py` already does with `_CLEAR_CACHE`, and say so in Design §2.
- [ ] **SHOULD** The contract check's "matching schema definition" is ambiguous.
  - In `v1.schema.json`, `ToolSummary` is duplicated under each response's own `$defs` (ToolPage, Changes, ToolDetail). `ToolDetail`, `Changes` and `Health` are response roots, not `$defs`. `RadarSighting`/`SightingOut` and `RadarStageHealth` aren't in the checked model list at all.
  - Fix: name the JSON-pointer mapping for each model. Require every duplicate `ToolSummary` to be checked. Include `SightingOut` and `StageHealth`.
- [ ] **SHOULD** History and untrusted shapes are untyped in Radar (`maturity_history: list[dict]`, `my_call_history: list[dict]`, `untrusted: dict[str, list[dict]]`), yet the card renders their fields.
  - One engineer will model them strictly, so a key drift makes the whole detail `incompatible`. Another will pass dicts through, so the frontend reads undefined.
  - Fix: specify loose models (fields from Radar's comments `{at, from_level, to_level, kind, surfaced}` and `{at, status, note, actor}`, all optional, `extra="ignore"`). State that the contract test can't cover them.
- [ ] **SHOULD** The sighting pairing order isn't stated. "10 most recent, newest first by `seen_at`" plus "matched by index" breaks if the UI sorts before pairing, because ties on `seen_at` reorder.
  - Fix: pair by index first (or by `url` == `untrusted.url`), then take the first 10 in the order Radar sent. Radar already returns them `seen_at DESC, id DESC`.
- [ ] **SHOULD** The settings-cache isolation is fragile: `monkeypatch.setenv` can't reach an `lru_cache`d `Settings` built earlier.
  - Fix: the autouse fixture should also call `get_settings.cache_clear()` before and after each test, or set the attribute on the cached instance.
- [ ] **NIT** The "stale cursor" naming and the message "radar list changed; reload the page" are inaccurate, since Radar's keyset cursors don't expire. Something like "invalid cursor; reload the page" is honest, and the internal state could be `bad_cursor`.
- [ ] **NIT** "Other `untrusted` fields as plain text under 'From sources'" — the only other field today is `snippet` (Radar strips URLs from it). Say "snippet" so the card is specified.
- [ ] **NIT** Allowing `https` in `radar_origin` has no use: Radar serves plain HTTP through uvicorn on loopback. Allowing only `http` is simpler and drops one example row.
- [ ] **NIT** "A hung Radar adds at most two 1.5 s waits" — httpx timeouts apply per phase and per read chunk, not to the whole request. It's true for a hung server but not for a slow-trickle one. Reword, or say the claim covers a hung server only.
- [ ] **NIT** Label the page section "Last 7 days" rather than "This week", so it isn't confused with Radar's ISO-week digest.

Cheaper alternative considered: The brief line alone plus a link to the vault digest note SecondBrain already indexes would get most of the weekday value for about a third of the files. You already chose the full page (2026-11-29), so I'm not reopening scope.

Relevant files:
- /Users/brentrossin/code/second-brain-feed6/docs/specs/010-radar-page-and-brief-line-feed-6.md
- /Users/brentrossin/code/second-brain-feed6/src/secondbrain/api/briefing.py (`_cache`, `_build_digest`)
- /Users/brentrossin/code/second-brain-feed6/src/secondbrain/api/dependencies.py (`lru_cache`d `get_settings`)
- /Users/brentrossin/code/second-brain-feed6/tests/conftest.py
- /Users/brentrossin/code/radar/src/radar/pipeline.py (`record_run` after each stage)
- /Users/brentrossin/code/radar/src/radar/store.py (`tool_detail` pairing, keyset cursor, `changes_since`)
- /Users/brentrossin/code/radar/src/radar/api_models.py (untyped history/untrusted)
- /Users/brentrossin/code/radar/docs/api/v1.schema.json (duplicated `ToolSummary` `$defs`)
- /Users/brentrossin/code/radar/launchd/com.radar.daily.plist (06:30 daily)
