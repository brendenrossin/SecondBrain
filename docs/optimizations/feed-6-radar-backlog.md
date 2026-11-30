# FEED-6 (Radar) optimization backlog

Deferred from the tri-review of `feat/feed-6-radar` (spec 010), 2026-11-29. No Critical or High
findings. Fixed in that branch: the brief-preset docstring now states the per-phase timeout
honestly, and the route filters test compares exact params. The spec's own
"Deferred from code review" list (spec 010, Risks) covers the earlier Witt code-review Lows.

| # | Sev | Source | Where | Item | Suggested fix |
|---|---|---|---|---|---|
| 1 | Medium | Security, Architect | `radar/line.py` `radar_summary`; `radar/client.py` `BRIEF_TIMEOUT` | No overall deadline on the brief's two Radar calls. httpx timeouts are per phase, so a Radar that trickles bytes can hold `/briefing` and `/digest` past 3 s | A monotonic deadline that skips `changes_since` once past ~1.5 s, or run `radar_summary` under a `concurrent.futures` timeout and return `(None, 0)` |
| 2 | Low | Security, Architect | `config.py` `_LOOPBACK_HOSTS`; `client.py` `Host` header | `localhost` goes through name resolution (via `/etc/hosts`, possibly to `::1`). The `Host: 127.0.0.1` header is fixed regardless of the origin | Normalise `localhost` to `127.0.0.1` in `validate_radar_origin` (or accept only `127.0.0.1`), and comment why Host is pinned |
| 3 | Low | Architect | `api/radar.py` `radar_page` / `radar_tool` | 2–3 serial Radar calls per page, Load more and row expand, health included | Cache `RadarHealth` for ~15 s, or skip health on cursor and detail calls; fetch tools and changes concurrently on the first page |
| 4 | Low | Security | `radar/client.py` `_get` | Response bodies are read whole, with no size cap | `self._http.stream(...)` with a ~2 MB byte cap, giving `unavailable` "oversized body" |
| 5 | Low | Security | `client.py` / `api/radar.py` `detail` | Upstream origin, paths, status and pydantic error locations are shown in the UI | Log the full detail and send a fixed message per state (or send the detail only when `settings.debug` is on) |
| 6 | Low | Quality | `radar/contract.py` `_shape` | The JSON Schema `format` (`date` vs `date-time`) isn't compared. A required field with no `properties` entry is skipped silently | Compare `format` on string branches; report a missing property as drift |
| 7 | Low | Quality | `config.py` `validate_radar_origin` | `http://127.0.0.1:` (falls back to port 80) and `:0` are accepted | Reject an empty or zero port with the loopback error; add test rows |
| 8 | Low | Quality | `RadarTools.tsx` | A SecondBrain-side non-2xx shows "Radar isn't responding". Clearing the search box keeps the old `q` filter | A distinct "SecondBrain couldn't load Radar" notice; clear `q` when the box empties |
| 9 | Low | Quality | `client.py` `tool()` | A 404 on a slug returns `state "ok"` with `data=None`, which contradicts `RadarResult`'s docstring | A `not_found` state mapped to the 404, or document ok-without-data |
| 10 | Low | Quality | `MorningBriefing.tsx` | `radar_line` is read through an unchecked cast (kept out of `types.ts` while PR #28 was open) | Now that #28 has merged, add the two fields to `BriefingResponse` in `types.ts` and drop the cast |
| 11 | Low | Architect | frontend Radar | The detail card refetches on every expand; superseded fetches aren't aborted; `lib/radar.ts` has its own `fetchJSON` | Cache the detail per slug; pass an `AbortSignal` per generation; share one fetch helper with `api.ts` |
| 12 | Low | Architect | `dependencies.py` `get_radar_client`; module constants | A new `httpx.Client` per request, even when Radar is disabled. Timeouts, `PAGE_LIMIT` and `FRESHNESS` are hard-coded | One lazily built client closed in the lifespan; move `FRESHNESS` and the timeouts into `Settings` |
