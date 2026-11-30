---
spec: 010-radar-page-and-brief-line-feed-6.md
spec_version: 0.2.0
reviewer: tester
round: 2
verdict: approve with changes
date: '2026-11-29'
---
## Tester review — 010 (Radar page and brief line, FEED-6)
Verdict: approve with changes

Coverage: 6 goals, 85 scenarios (17 client, 4 config, 4 contract, 20 routes, 15 line/briefing/digest, 20 page, 5 line/nav). Uncovered goals: none. Every goal has a happy path and a failure path. The gaps are scenarios that a cheap broken implementation would still pass.

- [x] **BLOCKER** The "never raises" claim for `radar_summary` and the briefing is only tested with failures the client already absorbs (ConnectError, 503). — Broken implementation that passes: `radar_summary` with no `try/except`. Then a naive `last_run_at` (an aware/naive datetime subtraction `TypeError`), a bug in `format_radar_line`, or `make_client` raising takes the whole briefing to 500. Goal 5 promises the briefing is unaffected. — Add `test_briefing_survives_radar_summary_internal_error`: Given `radar.line.make_client` is patched to raise `RuntimeError("boom")` (and, as a second case, health returns `last_run_at` "2026-11-29T14:30:00" with no offset). When GET /api/v1/briefing is requested. Then it's 200 with `radar_line` null and `radar_changes` 0, and exactly one WARNING record from `secondbrain.radar.line`. — resolved: radar_summary's whole body incl. make_client is in try/except Exception with one WARNING (Design §6); 'internal errors never reach the briefing' outline covers make_client raising, a naive last_run_at and format_radar_line raising (v0.3.0)

- [x] **BLOCKER** The client's "never raises" only maps `httpx.TransportError` (rule 2). `httpx.DecodingError` (a bad `Content-Encoding`) and `httpx.TooManyRedirects` are `RequestError`s, not `TransportError`s, so they escape. Neither is in the never-raises table. — Broken implementation that passes: `except httpx.TransportError` exactly as the spec says. — Add a case to `test_client_never_raises`: a 200 response with header `Content-Encoding: gzip` and body `b"not gzip"`, expecting state `unavailable` and no exception. Widen rule 2 to `httpx.RequestError`, or add a rule for it. — resolved: rule 2 widened to httpx.RequestError; broken Content-Encoding scenario added; DecodingError and TooManyRedirects are in the request-error table (v0.3.0)

- [ ] **SHOULD** `test_client_never_raises` only checks that the state is in the allowed set. — Broken implementation that passes: `except Exception: return unavailable` around everything. Rows 3, 4, 7, 8 and 9 of the mapping would be wrong and the property would still pass. — Have each (status, body) cell assert the exact state the table gives (e.g. 101 → incompatible, 204/empty → unavailable "non-JSON", 429 → incompatible, 599 → unavailable, 200 + invalid UTF-8 → unavailable, 200 + `{}` → incompatible). Name it `test_client_status_body_matrix_maps_per_table`.

- [ ] **SHOULD** Stale cursor depends on "a cursor was sent", but no scenario has a 400 without a cursor. — Broken implementation that passes: any 400 on `/v1/tools` becomes `stale_cursor`, so a filter error tells the user "reload the page". — Add `test_tools_400_without_cursor_is_incompatible`: Given healthy Radar whose `/v1/tools` returns 400 `{"error":"bad maturity"}` with no cursor sent. When `list_tools(maturity="hot")` is called. Then state is "incompatible" and detail contains "HTTP 400". Also make the existing stale-cursor scenario assert that detail equals "bad cursor 'zz'" (rule 6 says Radar's error text).

- [ ] **SHOULD** The health-gate outline only covers health 404 and schema_version 0. — Broken implementation that passes: the gate returns early only on `incompatible`, so a health 503 or ConnectError still calls the data endpoint. — Add rows to the outline: health `503` → unavailable, health `ConnectError` → unavailable, health 200 `ok:false` → ok (with the endpoint *requested*), each for all three methods.

- [ ] **SHOULD** The stall threshold isn't pinned. The scenarios use 23.5 h (line shown) and about 73.5 h (no line). — Broken implementation that passes: a 72 h or 24 h-plus threshold. — Add `test_fetch_run_48h_boundary`, parametrized: now 2026-12-01T14:29:00Z → line; 2026-12-01T14:31:00Z → (None, 0), with `/v1/changes` not requested.

- [ ] **SHOULD** The case of a missing `fetch` stage is untested. `stages` is `additionalProperties` in the schema, so a health response can omit `"fetch"`. — Broken implementation that passes: `stages["fetch"]` raising KeyError, which the caught-everything path then hides. — Add `test_health_without_fetch_stage_gives_no_line`: stages `{}` → (None, 0), `/v1/changes` not requested.

- [ ] **SHOULD** "the window does not include any earlier run" is not observable. — Replace it with something concrete. Given a mock `/v1/changes` that returns events filtered by the `since` it receives, with one event at 2026-11-28T15:00Z and one at 2026-11-29T15:00Z. Then the line is "Radar: 1 new". Otherwise delete the line; the `since` assertion already covers it.

- [ ] **SHOULD** No scenario uses `caplog` for the WARNING or the once-per-process INFO. Also, Design §6 says every non-ok state logs a WARNING, and that includes `disabled`, the default for cloners. That would warn on every cold briefing. — Settle it in the spec: `disabled` gives no warning. Add `test_disabled_radar_logs_nothing` and `test_unavailable_logs_one_warning`. Add `test_newer_schema_version_logs_info_once`: call twice, expect exactly one INFO, and reset the module flag in a fixture.

- [ ] **SHOULD** The briefing's 60-second cache is relied on (Design §6, Risks "once per 60-second cache window") but never tested for Radar. Also, the Radar briefing scenarios need the existing `_CLEAR_CACHE` patch (`tests/test_briefing_api.py:7`). Without it, test order decides the result. — Add `test_briefing_cache_covers_radar`: two GETs within the TTL, and the recording transport sees one `/v1/health` and one `/v1/changes`. State in the scenarios that `secondbrain.api.briefing._cache` is reset per test.

- [ ] **SHOULD** "Radar disabled makes no call from the briefing" doesn't say how the recording transport gets in. If `make_client` is patched to return an enabled client, the test can't pass. If it's patched to a client built with enabled=False, it doesn't test that the briefing honours `settings.radar_enabled`. — Spell it out: patch `make_client` with `lambda s: RadarClient.for_brief(s, transport=recording)`, use settings with `radar_enabled` false, and assert no request was made.

- [ ] **SHOULD** The contract check is ambiguous over duplicated `$defs`. `ToolSummary` appears twice (`responses.Changes.$defs` and `responses.ToolPage.$defs`). The maturity enum appears in 5 places, and `from_level` and `to_level` are separate. — Broken implementation that passes: `check_contract` inspects only `ToolPage.$defs.ToolSummary`, and the drift fixtures happen to mutate that copy. — Run each drift scenario once per copy, e.g. `test_required_drift_detected[Changes.ToolSummary]` and `[ToolPage.ToolSummary]`, plus enum drift on `ChangeItem.to_level`.

- [ ] **SHOULD** The contract has no nullability drift case. In the schema, `last_run_at`, `stars` and the other nullable fields are `anyOf [..., null]`. — Broken implementation that passes: the type check ignores `null` branches. Then Radar making `name` nullable passes the contract but breaks at runtime. — Add `test_nullability_drift_detected`: schema with `ToolSummary.name` as `anyOf [string, null]` → reports "ToolSummary.name".

- [ ] **SHOULD** `origin` (`discovered|seed|manual`) is an enum in the schema, and the contract list names only Level, MyCall and Kind. If the models type `origin` as a Literal, a new Radar origin makes the whole page `incompatible` and the contract test can't see it. — Either type `origin` as `str` and say so, or add it to the enum-equality assertion. Add a scenario either way: a tool with `origin` "imported" → state per the chosen rule.

- [ ] **SHOULD** Load more and combined filters. — Broken implementation that passes: Load more sends only `cursor=c1` and drops the active filters, or each chip click replaces the other filters. Radar then returns a mismatched page or a stale-cursor 400. — Add `test_load_more_keeps_filters`: with "hot" selected, Load more's URL contains `maturity=hot` and `cursor=c1`. Add `test_filters_combine`: click "rising" then "trial", and the URL contains both.

- [ ] **SHOULD** The frontend never surfaces the stale-cursor 422. Design §7.1 shows every non-2xx as `unavailable`, so Load more hitting the designed "radar list changed; reload the page" shows "Radar isn't responding". — Specify the behaviour and add `test_load_more_stale_cursor_shows_reload_message`: the second fetch returns 422 with `{"detail":"radar list changed; reload the page"}`, then that text is shown and the existing rows remain.

- [ ] **SHOULD** Sightings sorting and title-by-index aren't actually tested. — Broken implementation that passes: no sorting at all, because the fixture happens to be newest-first. Or it sorts first and then zips `untrusted.sightings[i]` by the new index, which attaches titles to the wrong sightings. The 1-sighting scenario can't catch this. — Add `test_sightings_sorted_and_titles_stay_matched`: 3 sightings given oldest-first, each with a distinct source_id and untrusted title. The card lists them newest-first, and each title sits in the same item as its own source_id and date. Also give the 12-sightings fixture in shuffled order.

- [ ] **SHOULD** The bad-slug examples `%2E%2E` and `a%2Fb` may never reach the route. Starlette decodes the path, so `a/b` misses `{slug}` and returns 404, and the test client may normalise dot segments. An implementer seeing that failure is likely to "fix" it by loosening the assertion. — Pin each row's expected status after a quick spike (likely 404 for `a%2Fb`). Keep "Radar received no request" as the invariant that can't be weakened. Add boundary rows: 200×"a" → 200 (forwarded), `a_b` → forwarded, `orca%0A` → 422 (guards `$`-before-newline if the check is hand-rolled with `re.match`).

- [ ] **SHOULD** The origin validator is missing cases the design claims. — Broken implementations that pass: case-sensitive host matching, or ignoring query and fragment. — Add to the accepted outline `HTTP://LOCALHOST:8730` → stored (state whether it's lower-cased). Add to the refused rows `http://127.0.0.1:8730?x=1`, `http://127.0.0.1:8730#f`, `http://[::1]:8730` and `http://:8730`, each with its exact expected message ("must not have a path" vs "must be a loopback"). Also add `http://127.0.0.1:99999`, so that `.port`'s own ValueError still produces the loopback message rather than an unrelated one.

- [ ] **NIT** `MorningBriefing mounts the line` doesn't check placement "directly below `<FeedBlock />`". Assert DOM order, or drop the claim.
- [ ] **NIT** The bad-query outline lacks `cursor=<501 characters>` → 422 with no Radar request.
- [ ] **NIT** `the routes run the client off the event loop` covers only `/api/v1/radar`. Add a row for `/api/v1/radar/tools/orca`.
- [ ] **NIT** "other `untrusted` fields as plain text" doesn't say how a nested object renders (the schema has arrays of arbitrary objects). Pin it, e.g. `JSON.stringify`, so the XSS scenario's "untrusted field" input is unambiguous.
- [ ] **NIT** Add a `since` normalisation case for the brief: `last_run_at` "2026-11-29T14:30:00.5+00:00" → sent as "2026-11-29T14:30:00Z".
- [ ] **NIT** `timeouts per purpose` checks config only. `httpx.Timeout(1.5)` is per operation, so "at most two 1.5 s waits" isn't a hard bound against a slow-drip server. Reword the Risks line, or accept it explicitly.
- [ ] **NIT** The conftest guard works only because `api.dependencies.get_settings` is an `lru_cache` first filled inside a test. Add `test_radar_disabled_under_test_env`: with a temporary `.env` setting `SECONDBRAIN_RADAR_ENABLED=true`, `Settings().radar_enabled` is False under the autouse fixture. Also note that Radar tests must build `Settings(...)` directly rather than call `setenv` and then `get_settings()`.

Evals: not applicable. There's no LLM behaviour in scope.

Files reviewed:
- /Users/brentrossin/code/second-brain-feed6/docs/specs/010-radar-page-and-brief-line-feed-6.md
- /Users/brentrossin/code/second-brain-feed6/src/secondbrain/api/briefing.py
- /Users/brentrossin/code/second-brain-feed6/src/secondbrain/api/dependencies.py
- /Users/brentrossin/code/second-brain-feed6/src/secondbrain/config.py
- /Users/brentrossin/code/second-brain-feed6/src/secondbrain/main.py
- /Users/brentrossin/code/second-brain-feed6/tests/conftest.py
- /Users/brentrossin/code/second-brain-feed6/tests/test_briefing_api.py (`_CLEAR_CACHE` pattern)
- /Users/brentrossin/code/second-brain-feed6/frontend/src/components/briefing/MorningBriefing.tsx
- /Users/brentrossin/code/second-brain-feed6/frontend/src/components/layout/Sidebar.tsx and MobileNav.tsx
- /Users/brentrossin/code/radar/docs/api/v1.schema.json (source of the duplicated-`$defs`, `origin` enum and `stages` findings)
