---
spec: 010-radar-page-and-brief-line-feed-6.md
spec_version: 0.1.0
reviewer: skeptic
round: 1
verdict: rework
date: '2026-11-29'
---
## Skeptic review — 010 (Radar page and brief line, FEED-6)
Verdict: rework

I checked the spec against Radar's real code: `~/code/radar/src/radar/api.py`, `api_models.py`, `store.py` (`list_tools`, `tool_detail`, `changes_since`, migrations), `maturity.py` (`event_kind`), `resolve.py` (`slugify`), `mcp_server.py` (`parse_since`), `docs/api/v1.schema.json`, and Radar specs 001 and 002. On the SecondBrain side I checked `api/briefing.py`, `config.py`, `models.py`, `MorningBriefing.tsx`, `MobileNav.tsx`, `Sidebar.tsx`, `lib/api.ts`, `lib/types.ts` and `next.config.ts`. Two findings break real behaviour against real Radar, so this is rework rather than approve with changes.

Unstated assumptions:
1. `schema_version` in `/v1/health` is an API contract version. It is not. It is the SQLite `PRAGMA user_version` (`api.py:103`, `store.user_version()`), so it changes whenever the database migrates. Not written anywhere.
2. `radar daily` runs at 06:30 local (Radar spec 001, launchd plist), so change events are stamped around 06:31. The brief window depends on this. Not written.
3. The time the iOS digest Shortcut fires, compared with Radar's 06:30 run. Not written.
4. The default for `radar_enabled`. Not written. FEED-1 set the precedent of off by default "so repo cloners aren't affected".
5. Radar's maturity can be the literal string `"unknown"`, not only null. The schema enum is hot/rising/established/faded/unknown. The spec's Intent and Goals list four levels and treat "unknown" as a null placeholder. Not written.
6. Sighting titles are not in `sightings[]`. `SightingOut` has no title. Titles live only in `untrusted.sightings[]`, a parallel array matched by index (`store.py:460-467`). Not written.
7. Radar's 404 for an unknown route is Starlette's plain-text "Not Found", not JSON. This interacts with the "a body that isn't JSON means unavailable" rule. Not written.
8. Jumps only ever go up to hot, rising or established (`maturity.py:261-271`). Not written, and the line property's generator ("arbitrary levels") contradicts it.
9. The `/api/v1/:path*` rewrite in `next.config.ts` covers the new routes. This holds and needs no change.
10. PR #28 doesn't touch `MorningBriefing.tsx`, `Sidebar.tsx` or `MobileNav.tsx`. Assumed, not stated.

- [x] **BLOCKER** Pinning `schema_version == 1` will break on Radar's very next feature. Radar spec 001 says "Changes within v1 are additive only; spec 002 will add tag and explainer fields". Radar spec 002 ships those fields as "migration v2" (line 298), which sets `user_version` to 2. `/v1/health` will then report `schema_version: 2`, and SecondBrain will show `incompatible` and drop the brief line, even though the `/v1` API is fully backward-compatible. That contradicts the spec's own Design §2 rule (`extra="ignore"` so additive fields don't break). Suggested fix: — resolved: compatibility = /v1 path + model validation; schema_version >= 1 only; contract test pins top-level version 'v1' (v0.2.0 Design §3)
  - Treat the `/v1` path plus pydantic validation as the contract.
  - Either treat `schema_version` as information only, or require only `>= 1`.
  - Rewrite the "different schema version" scenarios, and the contract test's "schema_version equals RADAR_SCHEMA_VERSION" check, to match. The fixture's top-level `"version": "v1"` is the right thing to pin.
- [x] **BLOCKER** The brief window "since yesterday 06:00 local" counts every change on two mornings in a row. Take a brief opened at 08:00 on day D: the window `[D-1 06:00, now)` includes both D-1's 06:30 run and D's 06:30 run. Each "new" tool and each jump shows up two days running, and `radar_changes` makes the push digest fire twice for one event. A line meant for "noticing new arrivals" would then overstate them every day. Suggested fix: set `since` to the most recent local 06:00 at or before now, which covers exactly the latest run. Alternatively, anchor on `stages.maturity.last_run_at` from the health response the code already fetches. If the overlap is wanted, say so explicitly and accept the double notification. Either way, add a scenario that pins the behaviour for a brief taken after today's run. — resolved: since = stages.fetch.last_run_at (latest run), so each run's changes appear and notify once; next-morning and stalled scenarios added (v0.2.0 Design §6)
- [ ] **SHOULD** Make the mapping table complete and say which rule wins.
  - 3xx is unmapped: the redirect scenario expects `incompatible`, but the table doesn't list it.
  - 1xx is unmapped too, though the never-raises property covers 100–599.
  - A plain-text 404 matches both "404 means incompatible" and "a body that isn't JSON means unavailable". Two engineers will order these checks differently.
  - Fix: state "status code is classified before the body is parsed", and add 1xx/3xx/other rows.
- [ ] **SHOULD** Say that the models' Level type includes `"unknown"`, and that the contract test compares enum values, not just JSON types. Otherwise someone writes `Literal["hot","rising","established","faded"]` from the Intent. Every tool whose maturity is `"unknown"` then fails validation and turns the whole page `incompatible`. The "compatible type" check would still pass, because both are `string`. Also decide whether the maturity filter offers "unknown", and whether the chip shows "unknown" for both null and the literal value.
- [ ] **SHOULD** Spell out how a sighting row gets its title. Either pair `sightings[i]` with `untrusted.sightings[i]` by index, or render the untrusted list separately under "From sources". The XSS scenario ("a sighting whose title is `<img…>`") assumes a title on the sighting, and Radar doesn't have one there.
- [ ] **SHOULD** Resolve the `types.ts` contradiction. Design §6 puts Radar types outside `types.ts` because PR #28 rewrites it, and Risks says only `models.py` is touched from PR #28's list. But the Files table updates `frontend/src/lib/types.ts` (`BriefingResponse.radar_line` and `radar_changes`). Either accept that two-field conflict in Risks, or have `RadarLine` take a local type extension from `lib/radar.ts`.
- [ ] **SHOULD** Write down the `radar_enabled` default. I recommend `false`, matching `feed_enabled`. With `true`, every clone of the repo shows `unavailable` and logs a warning on every briefing cache miss.
- [ ] **SHOULD** Name the test injection point for the routes and the briefing. Options are a FastAPI dependency (`get_radar_client`) or a module-level factory to monkeypatch. `_radar_summary(settings, now)` takes no client, so the briefing scenarios can't inject `MockTransport` as the spec is written. Two engineers will wire this differently.
- [ ] **SHOULD** Weigh the page's size against Radar's own 8-weekend keep-or-cut check. The full page (filters, cursor paging, detail card with histories) is most of the frontend work, and Radar may be cut within about two months. A smaller first slice covers the stated outcomes ("notice new arrivals", "browse during weekend review"):
  - the brief line;
  - "This week";
  - a flat list;
  - a link to the vault digest that is already indexed.
- [ ] **NIT** The jump-grouping property generates "arbitrary levels", but the line format only lists hot, rising and established. Either restrict the generator to those, or define how other or null `to_level` values are counted, so "numbers sum to total" can hold.
- [ ] **NIT** `_radar_summary` in `briefing.py` (Design §5) and `radar_summary` in `radar/line.py` (Files table) name the same function differently. Pick one home.

Cheaper alternative considered: ship the brief line and digest count first, with the version check and window fixes above, plus a read-only "This week" list on `/radar` that links to the weekly vault digest. Add filters, paging and detail cards only if Radar passes its keep-or-cut check.

Key paths:
- /Users/brentrossin/code/second-brain-feed6/docs/specs/010-radar-page-and-brief-line-feed-6.md
- /Users/brentrossin/code/radar/src/radar/api.py (health `schema_version` is `store.user_version()`, line 103)
- /Users/brentrossin/code/radar/docs/specs/002-radar-triage-grounded-haiku-explainers-and-tags-behind-an-eval-gate.md (line 298, "migration v2")
- /Users/brentrossin/code/radar/src/radar/store.py (lines 460-467 parallel sightings arrays; lines 672-692 `changes_since`)
- /Users/brentrossin/code/radar/docs/api/v1.schema.json (Level enum includes "unknown")
- /Users/brentrossin/code/second-brain-feed6/frontend/src/lib/types.ts
