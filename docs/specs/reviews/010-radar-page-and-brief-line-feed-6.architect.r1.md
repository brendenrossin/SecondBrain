---
spec: 010-radar-page-and-brief-line-feed-6.md
spec_version: 0.1.0
reviewer: architect
round: 1
verdict: approve with changes
date: '2026-11-29'
---
## Architect review — 010
Verdict: approve with changes

- [x] **BLOCKER** The `schema_version == 1` pin checks the wrong number. In Radar, `/v1/health` returns `schema_version=store.user_version()` (`/Users/brentrossin/code/radar/src/radar/api.py:103`), and that is the SQLite `PRAGMA user_version`, i.e. the database migration level. It is not the version of the API contract. Radar spec 002 already plans "migration v2 on 001's ladder" (`/Users/brentrossin/code/radar/docs/specs/002-...md:297-298`) and only adds fields to `/v1`. As specced, the day Radar 002 ships, `/radar` reads `incompatible` and the brief line disappears, even though the `/v1` responses still parse. That cancels the point of `extra="ignore"` (Design §2), and the spec's own Non-Goal says tags "arrive with Radar spec 002 and a /v1 field". — Suggested fix: let the `/v1` path prefix plus pydantic validation decide compatibility, which you already have. Treat `schema_version` as `>= RADAR_SCHEMA_VERSION`: a higher value is `ok` and logs once at info. A value below 1 is `incompatible`. Update the "schema_version 2" scenarios to match: two for the client, one for the proxy route, one for the briefing. If you want a real contract-version handshake, that needs a Radar spec, because the Intent says Radar doesn't change. — resolved: compatibility = /v1 path + model validation; schema_version only needs >= 1 (higher is ok, logged once); scenarios rewritten (v0.2.0 Design §3)

- [ ] **SHOULD** The design gives no way to inject the client into the routes or the briefing. The `RadarClient` constructor takes a transport, but the routes and `_build_briefing` would call `RadarClient.from_settings(settings)`, and the API scenarios have no way to supply `httpx.MockTransport`. There is a second problem. `tests/conftest.py` uses the real `get_settings()`, which loads the repo `.env`. If Brent's `.env` sets `SECONDBRAIN_RADAR_ENABLED=true`, the existing `tests/test_briefing_api.py` and `tests/test_briefing.py` would call the live Radar on 127.0.0.1:8730. — Suggested fix:
  - Add a `get_radar_client` FastAPI dependency in `api/dependencies.py`, matching how `get_settings`, `get_embedder` and `get_vector_store` are already exposed.
  - Add a module-level factory in `radar/line.py` that the briefing calls and tests can patch.
  - Add an autouse conftest fixture that forces Radar off or mocked.
  - State `radar_enabled: bool = False` as the default, matching `feed_enabled` ("off by default so repo cloners aren't affected", `config.py:88`). The spec never states the default.

- [ ] **SHOULD** Hypothesis isn't installed. `pyproject.toml` has no `hypothesis` in either dev group, and the Files table doesn't list `pyproject.toml` or `uv.lock`. Both Properties tests would fail on `main`. PR #28 / spec 006 adds it (`006-...md:734,761`: `uv add --dev hypothesis` into `[dependency-groups] dev`). — Suggested fix: extend Design §7's byte-identical rule to PR #28's `pyproject.toml` and `uv.lock` changes, or wait for PR #28 to merge. Add both files to the Files table.

- [ ] **SHOULD** The line format and the property contradict each other on jump levels. Radar's `ChangeItem.to_level` is `hot|rising|established|faded|unknown|null` (`/Users/brentrossin/code/radar/docs/api/v1.schema.json:30-46`). The line format only names `hot, rising, established` for jumps. Yet the property requires "numbers always sum to the total" over "arbitrary levels". A jump to `faded`, `unknown` or null is either dropped, which breaks the property, or rendered in an unspecified way. — Suggested fix: specify the full ordering, e.g. hot, rising, established, faded, unknown, with null counted as `unknown`. Or define the total as the sum of rendered segments. Also tell the page's "unknown when null" chip that `"unknown"` is a real Radar maturity value, not only null.

- [ ] **SHOULD** `frontend/src/lib/types.ts` is in the Files table, which contradicts Design §6 ("not in `api.ts` or `types.ts`, because PR #28 rewrites both"). It also contradicts the Risks claim that `models.py` is the only overlapping file. PR #28 edits `types.ts` (`006-...md:739`). — Suggested fix: have `RadarLine` take a `line: string | null` prop. Declare `radar_line`/`radar_changes` in `lib/radar.ts` as `type BriefingRadarFields`, and read it in `MorningBriefing` through an intersection type. Either way, drop `types.ts` from the list or correct the Risks bullet.

- [ ] **SHOULD** Errors are attributed to the wrong side in two places:
  - **Stale cursor.** `cursor` is passed through opaquely. A stale or garbage cursor makes Radar return 400 (`api.py:120-124`), which the 4xx rule maps to `incompatible`. The whole page would then claim that Radar's API doesn't match.
  - **TrustedHost rejection.** Radar's TrustedHost middleware returns a plain-text 400. Under §3 that matches both "any other 4xx" (`incompatible`) and "a body that isn't JSON" (`unavailable`).

  Suggested fix: say that the status code is checked before the body. For a 400 on `/v1/tools` when a cursor was sent, return SecondBrain's 422 (or `next_cursor=null` with a notice) instead of `incompatible`.

- [ ] **NIT** The XSS scenario targets "a sighting whose title". `SightingOut` has no `title`. Titles and snippets live only under `untrusted.sightings[]` (`/Users/brentrossin/code/radar/src/radar/api_models.py:50`). Name that path in the scenario so the test exercises the real field.

- [ ] **NIT** The two sections disagree on where `_radar_summary` lives. Design §5 says it is a private function in `api/briefing.py`, while the Files table puts `radar_summary` in `radar/line.py`. Pick one; `line.py` is the cleaner choice.

- [ ] **NIT** The window "since yesterday 06:00 local" grows to about 41 hours for an evening load. If Radar's daily run lands after 06:00, the same events show on two consecutive mornings' lines. That's fine if intended. Otherwise anchor to the most recent 06:00.

Decisions worth an ADR:
- What SecondBrain treats as Radar compatibility. Today the spec uses the `/v1` path, the `schema_version` field and runtime validation, and `schema_version` is Radar's DB migration level. Undoing this once both repos depend on it is costly.
- Folding `radar_changes` into the digest `count`, so Radar-only days now send a notification. This changes the behaviour of the shared re-engagement channel.

Files checked:
- `/Users/brentrossin/code/second-brain-feed6/src/secondbrain/api/briefing.py`
- `/Users/brentrossin/code/second-brain-feed6/src/secondbrain/config.py`
- `/Users/brentrossin/code/second-brain-feed6/src/secondbrain/models.py`
- `/Users/brentrossin/code/second-brain-feed6/src/secondbrain/main.py`
- `/Users/brentrossin/code/second-brain-feed6/pyproject.toml`
- `/Users/brentrossin/code/second-brain-feed6/tests/conftest.py`
- `/Users/brentrossin/code/second-brain-feed6/frontend/src/components/briefing/MorningBriefing.tsx`
- `/Users/brentrossin/code/second-brain-feed6/frontend/src/components/layout/Sidebar.tsx`
- `/Users/brentrossin/code/second-brain-feed6/frontend/src/components/layout/MobileNav.tsx`
- `/Users/brentrossin/code/radar/src/radar/api.py`
- `/Users/brentrossin/code/radar/docs/api/v1.schema.json`
- `/Users/brentrossin/code/radar/docs/specs/002-radar-triage-grounded-haiku-explainers-and-tags-behind-an-eval-gate.md`
