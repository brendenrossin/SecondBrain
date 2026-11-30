---
id: '010'
title: Radar page and brief line (FEED-6)
project: second-brain
tier: standard
status: Draft
version: 0.1.0
created: '2026-11-29'
updated: '2026-11-29'
tags: []
history:
- status: Draft
  date: '2026-11-29'
  note: created
---
# 010 — Radar page and brief line (FEED-6)

## Intent
Radar (`~/code/radar`, a separate service, ADR-011) now keeps one record per dev tool, harness,
add-on or technique that other engineers adopt. Each record has a maturity computed by code
(hot / rising / established / faded) and my own call (assess / trial / adopt / pass). Today I can
only see it through Radar's MCP tools in a Claude session, or in the weekly vault digest. I want
SecondBrain, my single UI, to show it in two places, so that I can browse it on desktop or phone
during the weekend review and notice new arrivals on weekday mornings without opening a Claude
session:
- a `/radar` page;
- one "new on the radar" line in the morning briefing.

SecondBrain stays a read-only window. It proxies Radar's local `/v1` read API and stores none of
Radar's data. When Radar is down, turned off or speaking a different API version, the page says
so plainly and the brief simply leaves the line out.

## Goals
1. Proxy Radar's `/v1` read API through SecondBrain's FastAPI with one small, typed client, pinned
   to Radar's v1 schema (`schema_version` 1), so the browser and phone never reach Radar directly.
2. Show a `/radar` page that lists tools with maturity, my call and kind, filters by those three
   plus a text search, and expands a row into a detail card.
3. Show "What changed this week" on the page, from Radar's change events for the last 7 days.
4. Add one line to the morning briefing, e.g. `Radar: 2 new · 1 → established`, covering changes
   since yesterday 06:00 local, and fold its count into the push digest.
5. Degrade to a clear state when Radar is disabled, unreachable or incompatible: the page shows
   which, and the briefing, digest and every other SecondBrain surface are unaffected.
6. Reach the page from both `Sidebar.tsx` and `MobileNav.tsx`.

## Non-Goals
- **Solo vs work tags.** Radar v1 has no tags. They arrive with Radar spec 002 (Haiku triage)
  and a `/v1` field. The page shows Radar's `kind` chip instead. Tracked in `docs/ROADMAP.md`
  (FEED-6 row note) and in Radar spec 002.
- **Setting my call from SecondBrain.** Radar's read API is GET-only by design (Radar spec 001,
  "Writes stay in MCP for v1"). I set calls with `radar_mark` in a Claude session. A write path
  would need a Radar spec first.
- **Rendering Radar's weekly digest.** The digest is a vault note (`Radar/Digests/YYYY-Www.md`),
  which SecondBrain already indexes the usual way. `/v1/digests/*` isn't used.
- **Storing, caching or indexing Radar data in SecondBrain.** No new table, file or store. The
  briefing's existing 60-second in-memory cache is the only reuse.
- **Changing Radar.** No Radar code changes. If the contract needs to change, that's a Radar spec.
- **A Radar health dashboard.** Health is used only to decide the page state, plus a one-line
  warning when Radar's last run had a failed stage.

## Design
```mermaid
flowchart LR
  subgraph RADAR["Radar (separate repo, unchanged)"]
    API["radar api · 127.0.0.1:8730 · GET /v1/*"]
  end
  subgraph SB["SecondBrain backend"]
    CFG["config.py (CHANGED) · radar_enabled · radar_origin"] --> CL
    CL["radar/client.py (NEW) · RadarClient · sync httpx · Host: 127.0.0.1 · no redirects · timeouts"]
    MOD["radar/models.py (NEW) · pydantic mirrors of v1 schema · RADAR_SCHEMA_VERSION = 1"]
    CL --> MOD
    RAPI["api/radar.py (NEW) · GET /api/v1/radar · GET /api/v1/radar/tools/{slug}"] -->|to_thread| CL
    BR["api/briefing.py (CHANGED) · radar_line + radar_changes · digest segment"] -->|inside existing to_thread| CL
  end
  CL -->|"GET /v1/health · /v1/tools · /v1/tools/{slug} · /v1/changes"| API
  subgraph UI["Next.js frontend"]
    LIB["lib/radar.ts (NEW) · types + fetchers"]
    PAGE["app/(dashboard)/radar/page.tsx (NEW) · state notice · this week · filters · rows → detail card"]
    LINE["components/radar/RadarLine.tsx (NEW) · on MorningBriefing (CHANGED)"]
    NAV["Sidebar.tsx + MobileNav.tsx (CHANGED) · /radar entry"]
  end
  PAGE --> LIB --> RAPI
  LINE -->|"briefing.radar_line"| BR
```

**Key decisions**

1. **One sync client, run off the event loop.** `secondbrain/radar/client.py` holds `RadarClient`, a
   thin wrapper over `httpx.Client`. The briefing builder is already synchronous and runs in
   `asyncio.to_thread`. The new Radar routes call the client through `asyncio.to_thread` too, so
   there's one client style and no blocking I/O on the loop.
   - **Origin:** `SECONDBRAIN_RADAR_ORIGIN`, default `http://127.0.0.1:8730`. A validator accepts
     only `http`/`https` with host `127.0.0.1` or `localhost` and no path. Radar refuses any
     other host (TrustedHost), and this guarantees no request leaves the machine.
   - **Requests:** GET only, `follow_redirects=False`, header `Host: 127.0.0.1`.
   - **Timeouts:** 3 s for page calls (connect 1 s). The briefing uses 1.5 s total per call, so a
     hung Radar can't make the morning brief slow.
   - **Transport injection:** the constructor takes an optional `httpx.BaseTransport`, so tests use
     `httpx.MockTransport` and never touch a real socket.
2. **Pinned to v1, checked twice.**
   - The path prefix `/v1` pins the major version. Radar answering `/v1/health` with 404 means "not
     v1", which maps to `incompatible`.
   - `GET /v1/health` must return `schema_version == RADAR_SCHEMA_VERSION` (1), or the state is
     `incompatible`.
   - Every Radar response is parsed into pydantic models in `secondbrain/radar/models.py`. They
     mirror `docs/api/v1.schema.json` from the Radar repo, with `extra="ignore"` so an additive
     Radar field doesn't break SecondBrain. A missing or wrongly typed required field is a
     `ValidationError`, which maps to `incompatible`.
   - A committed copy of the schema (`tests/fixtures/radar/v1.schema.json`) and a contract test
     check that every field the models require is required in the schema with a compatible type.
     A Radar schema change shows up as a red test when the fixture is refreshed.
3. **Four states, one mapping, in the client.** The client never raises to its callers. It
   returns `RadarResult[T]` = `(state, data | None, detail | None)`, where state is one of:

   | State | When | Page shows |
   |---|---|---|
   | `ok` | health OK, schema matches, data parsed | the radar |
   | `disabled` | `radar_enabled` is false (no network call is made) | "Radar is turned off in SecondBrain settings (`SECONDBRAIN_RADAR_ENABLED`)." |
   | `unavailable` | connect error, timeout, 5xx, or a body that isn't JSON | "Radar isn't responding at {origin}. Is `com.radar.api` running?" |
   | `incompatible` | 404 on `/v1/health`, schema_version ≠ 1, a response that fails validation, or any other 4xx | "Radar's API doesn't match what SecondBrain expects (v1, schema 1); found {detail}." |

   A 404 on `/v1/tools/{slug}`, after a good health check, is the one exception. It's a real
   "no such tool" and becomes SecondBrain's HTTP 404 `no radar tool '<slug>'`.
4. **Two proxy routes, shaped for the page.** Neither route ever returns 5xx for a Radar
   problem. They return 200 with the state, so the page can render it.
   - `GET /api/v1/radar?maturity=&status=&kind=&q=&cursor=` returns `RadarPageResponse`:
     - `state`, `detail` and `health_ok` (false when Radar's last run had a failed stage);
     - `tools` and `next_cursor`, from `GET /v1/tools` with `limit=50`;
     - `week`, from `GET /v1/changes?since=<now − 7 days, UTC>`. It's only filled on the first page
       (no `cursor`), so "load more" doesn't re-fetch it.

     The filters are typed as `Literal` query parameters with Radar's own values, so a bad value
     is SecondBrain's 422, not a forwarded 400. `q` is capped at 100 characters, and `cursor` is
     passed through opaquely. Health is called first; if it isn't `ok`, no other Radar call is
     made.
   - `GET /api/v1/radar/tools/{slug}` returns `RadarToolResponse`, with `state`, `detail` and
     `tool` (the detail card). The slug must match `^[^\W_][\w-]{0,199}$`, unicode-aware like
     Radar's slugify, or the response is 422. This rules out `.`, `..`, `/` and empty slugs. It
     is URL-quoted before it's sent.
5. **The brief line is computed in the briefing, never fatal.**
   - `_radar_summary(settings, now)` runs inside `_build_briefing`. It does a health check, then
     `GET /v1/changes?since=<yesterday 06:00 local, as UTC>`, and returns `(line | None, count)`.
     Any non-`ok` state gives `(None, 0)` and logs a warning. It never raises.
   - **Line format:** segments joined with ` · ` after `Radar: `, in this order:
     - `N new`;
     - jumps grouped by `to_level`, as `N → <level>` (levels in Radar order: hot, rising,
       established);
     - `N buzzing`;
     - `N revived`;
     - `N faded`.

     When there are no changes, the line is `None`.
   - `BriefingResponse` gains `radar_line: str | None = None` and `radar_changes: int = 0`. The
     existing 60-second briefing cache covers both.
   - The digest gets a `N on Radar` segment, placed after the feed segments, and `count` includes
     `radar_changes`. A day with only Radar changes therefore still notifies. That matches the
     digest's "count = things worth surfacing" rule.
6. **Frontend: separate files, so PR #28 merges cleanly.**
   - Radar types and fetchers live in a new `frontend/src/lib/radar.ts`, not in `api.ts` or
     `types.ts`, because PR #28 (spec 006) rewrites both. They reuse the same `/api/v1` base and
     30-second timeout pattern.
   - The page (`app/(dashboard)/radar/page.tsx`) shows, top to bottom:
     1. the state notice, when the state isn't `ok`;
     2. a warning line when `health_ok` is false;
     3. "This week", grouped New / Jumps / Buzz / Revived / Faded and hidden when empty;
     4. filters: maturity chips, my-call chips, a kind select and a search box;
     5. tool rows, followed by "Load more" when `next_cursor` is set.
   - **Rows** show the name, a kind chip, a maturity chip (hot, rising, established, faded, or
     "unknown" when null), a my-call chip (or "—"), stars with the 7-day delta, and last seen.
   - **Clicking a row** expands a detail card from `/api/v1/radar/tools/{slug}`. It shows the note,
     aliases, maturity history, my-call history, and the 10 most recent sightings (date, source,
     link). A footnote says "Set my call with `radar_mark` in a Claude session".
   - **Third-party text is data.** Every Radar string is rendered as a React text node; there's no
     `dangerouslySetInnerHTML`. An external `href` is rendered only when it matches `^https?://`,
     with `rel="noopener noreferrer nofollow"` and `target="_blank"`. The `untrusted` envelope's
     fields are shown as plain text under a "From sources" label.
   - **`RadarLine.tsx`** renders `briefing.radar_line` as a link to `/radar` on `MorningBriefing`,
     directly below `<FeedBlock />`. It renders nothing when the line is null.
   - **Nav:** a `/radar` entry with lucide's `Radar` icon in Sidebar's `toolsNavItems` (with a
     `NAV_COLORS` entry) and in MobileNav's `moreItems`, right after Feed.
7. **Vitest comes from PR #28, byte-identical.** `main` has no frontend test runner yet; PR #28 adds
   vitest. If PR #28 has merged when the build reaches the frontend, rebase onto `main`.
   Otherwise, take PR #28's exact `frontend/package.json`, `frontend/package-lock.json` and
   `frontend/vitest.config.ts` (from `origin/feat/006-feed-2-slice-1`) in one commit, so git
   sees identical changes on both sides and merges them cleanly. Add no other frontend dependency.

## Acceptance Criteria
```gherkin
Feature: Radar client (secondbrain/radar/client.py), tested with httpx.MockTransport

  Scenario: healthy v1 Radar returns parsed tools
    Given a mock Radar whose /v1/health returns ok true and schema_version 1
    And whose /v1/tools returns one tool "orca" with maturity "hot"
    When RadarClient.list_tools() is called
    Then the result state is "ok"
    And the result data has one tool with slug "orca" and maturity "hot"

  Scenario: every request uses GET, Host 127.0.0.1 and no redirects
    Given a mock Radar that records requests
    When RadarClient.list_tools(maturity="hot", q="mcp") is called
    Then every recorded request is a GET with header Host "127.0.0.1"
    And the /v1/tools request has query maturity=hot, q=mcp, limit=50

  Scenario: a redirect is not followed
    Given a mock Radar whose /v1/health returns 302 to "https://example.com/"
    When RadarClient.health() is called
    Then the result state is "incompatible"
    And no request was sent to example.com

  Scenario: Radar is down
    Given a mock transport that raises httpx.ConnectError
    When RadarClient.list_tools() is called
    Then the result state is "unavailable"
    And the result detail contains "127.0.0.1:8730"
    And no exception is raised

  Scenario: Radar times out
    Given a mock transport that raises httpx.ReadTimeout
    When RadarClient.changes_since(since) is called
    Then the result state is "unavailable"
    And no exception is raised

  Scenario: Radar returns a 5xx or a non-JSON body
    Given a mock Radar whose /v1/health returns 503 with {"error": "store error: OperationalError"}
    When RadarClient.health() is called
    Then the result state is "unavailable"
    And the result detail contains "503"

  Scenario: Radar has no v1 API
    Given a mock Radar whose /v1/health returns 404
    When RadarClient.list_tools() is called
    Then the result state is "incompatible"
    And the result detail contains "404"
    And /v1/tools was not requested

  Scenario: Radar reports a different schema version
    Given a mock Radar whose /v1/health returns schema_version 2
    When RadarClient.list_tools() is called
    Then the result state is "incompatible"
    And the result detail contains "schema_version 2"

  Scenario: a response missing a required field is incompatible
    Given a healthy mock Radar whose /v1/tools returns a tool without "slug"
    When RadarClient.list_tools() is called
    Then the result state is "incompatible"
    And the result detail contains "slug"

  Scenario: an additive Radar field is ignored
    Given a healthy mock Radar whose /v1/tools tool carries an extra field "tags"
    When RadarClient.list_tools() is called
    Then the result state is "ok"

  Scenario: disabled Radar makes no network call
    Given settings with radar_enabled false
    When RadarClient.from_settings(settings).list_tools() is called
    Then the result state is "disabled"
    And the mock transport received no request

Feature: Radar origin setting (config.py)

  Scenario: the default origin is loopback
    Given no SECONDBRAIN_RADAR_ORIGIN
    Then Settings().radar_origin is "http://127.0.0.1:8730"

  Scenario: a non-loopback origin is refused
    Given SECONDBRAIN_RADAR_ORIGIN is "http://radar.example.com:8730"
    When Settings() is constructed
    Then a pydantic ValidationError is raised whose message contains "radar_origin must be a loopback"

  Scenario: an origin with a path is refused
    Given SECONDBRAIN_RADAR_ORIGIN is "http://127.0.0.1:8730/v1"
    When Settings() is constructed
    Then a pydantic ValidationError is raised whose message contains "radar_origin must not have a path"

Feature: Radar contract (tests/fixtures/radar/v1.schema.json)

  Scenario: SecondBrain's models match the pinned schema
    Given the committed copy of Radar's v1.schema.json
    Then schema_version in it equals RADAR_SCHEMA_VERSION
    And every required field of RadarToolSummary, RadarToolDetail, RadarChanges and RadarHealth is required in the matching schema definition
    And each of those fields' JSON types are compatible with the schema's

  Scenario: a drifted schema fails the contract test
    Given a copy of the schema with "slug" removed from ToolSummary.required
    When the contract check runs against it
    Then it reports "ToolSummary.slug"

Feature: Radar proxy routes (api/radar.py)

  Scenario: the page payload on a healthy Radar
    Given a healthy mock Radar with 2 tools and 1 "new" change this week
    When GET /api/v1/radar is requested
    Then the response is 200 with state "ok", 2 tools, health_ok true
    And week.new has 1 tool

  Scenario: the week window is the last 7 days
    Given a fixed clock at 2026-11-29T12:00:00Z
    When GET /api/v1/radar is requested
    Then Radar received /v1/changes with since "2026-11-22T12:00:00Z"

  Scenario: a follow-up page skips the week
    When GET /api/v1/radar?cursor=abc is requested
    Then Radar received /v1/tools with cursor "abc"
    And Radar did not receive /v1/changes
    And the response week is null

  Scenario: filters are forwarded
    When GET /api/v1/radar?maturity=rising&status=trial&kind=harness&q=agent is requested
    Then Radar received /v1/tools with maturity=rising, status=trial, kind=harness, q=agent

  Scenario: a bad filter is rejected before reaching Radar
    When GET /api/v1/radar?maturity=lukewarm is requested
    Then the response is 422
    And Radar received no request

  Scenario: an over-long search is rejected
    When GET /api/v1/radar with q of 101 characters is requested
    Then the response is 422

  Scenario: Radar down gives a 200 with the state, not a 5xx
    Given a mock transport that raises httpx.ConnectError
    When GET /api/v1/radar is requested
    Then the response is 200 with state "unavailable", tools [] and week null

  Scenario: Radar incompatible gives a 200 with the state
    Given a mock Radar whose /v1/health returns schema_version 2
    When GET /api/v1/radar is requested
    Then the response is 200 with state "incompatible" and a detail containing "schema_version 2"

  Scenario: a failed Radar stage is surfaced as a warning
    Given a mock Radar whose /v1/health returns ok false
    When GET /api/v1/radar is requested
    Then the response state is "ok" and health_ok is false

  Scenario: tool detail
    Given a healthy mock Radar with tool "orca"
    When GET /api/v1/radar/tools/orca is requested
    Then the response is 200 with state "ok" and tool.slug "orca"

  Scenario: tool detail for an unknown slug
    Given a healthy mock Radar whose /v1/tools/nope returns 404 {"error": "no tool 'nope'"}
    When GET /api/v1/radar/tools/nope is requested
    Then the response is 404 with detail "no radar tool 'nope'"

  Scenario: a dot-segment slug is rejected
    When GET /api/v1/radar/tools/.. is requested
    Then the response is 422 or 404 from SecondBrain
    And Radar received no request

  Scenario: a unicode slug is quoted, not rejected
    When GET /api/v1/radar/tools/café is requested
    Then Radar received a request for path "/v1/tools/caf%C3%A9"

  Scenario: the routes run the client off the event loop
    When GET /api/v1/radar is requested
    Then the client call went through asyncio.to_thread

Feature: Radar line in the briefing and digest (api/briefing.py)

  Scenario: the brief line summarises changes since yesterday 06:00 local
    Given a healthy mock Radar whose /v1/changes returns 2 new, 1 jump to "established" and 1 faded
    When GET /api/v1/briefing is requested
    Then radar_line is "Radar: 2 new · 1 → established · 1 faded"
    And radar_changes is 4
    And Radar received /v1/changes with since equal to yesterday 06:00 local time converted to UTC

  Scenario: jumps are grouped by target level in Radar's order
    Given /v1/changes returns jumps to "established", "hot" and "established", and 1 buzz
    When GET /api/v1/briefing is requested
    Then radar_line is "Radar: 1 → hot · 2 → established · 1 buzzing"

  Scenario: no changes means no line
    Given a healthy mock Radar whose /v1/changes has every list empty
    When GET /api/v1/briefing is requested
    Then radar_line is null and radar_changes is 0

  Scenario: Radar down leaves the briefing intact
    Given a mock transport that raises httpx.ConnectError
    When GET /api/v1/briefing is requested
    Then the response is 200
    And radar_line is null and radar_changes is 0
    And the task sections are unchanged
    And no exception is raised

  Scenario: Radar incompatible leaves the briefing intact
    Given a mock Radar whose /v1/health returns 404
    When GET /api/v1/briefing is requested
    Then the response is 200 and radar_line is null

  Scenario: Radar disabled makes no call from the briefing
    Given settings with radar_enabled false
    When GET /api/v1/briefing is requested
    Then radar_line is null
    And the mock transport received no request

  Scenario: the digest carries a Radar segment and count
    Given a briefing with no tasks, no feed items and radar_changes 3
    When the digest is built
    Then the body is "3 on Radar"
    And count is 3

  Scenario: the digest stays all-clear without Radar changes
    Given a briefing with no tasks, no feed items and radar_changes 0
    When the digest is built
    Then the body is "All clear — nothing needs attention." and count is 0

Feature: Radar page (frontend, vitest + Testing Library, fetch mocked)

  Scenario: the page lists tools with their chips
    Given /api/v1/radar returns state "ok" with tool "Orca" (kind harness, maturity hot, my_call trial)
    When the Radar page renders
    Then a row shows "Orca", "harness", "hot" and "trial"

  Scenario: a null maturity and my call render as placeholders
    Given a tool with maturity null and my_call null
    When the Radar page renders
    Then its row shows "unknown" and "—"

  Scenario: "This week" groups the week's changes
    Given week has 1 new tool "Herder" and 1 jump of "Orca" to "established"
    When the Radar page renders
    Then a "This week" section shows "Herder" under New and "Orca → established" under Jumps

  Scenario: an empty week hides the section
    Given week has every list empty
    When the Radar page renders
    Then no "This week" heading is present

  Scenario: choosing a maturity filter refetches
    When the user clicks the "rising" maturity chip
    Then fetch is called with "/api/v1/radar?maturity=rising"

  Scenario: Load more appends the next page
    Given the first response has next_cursor "c1"
    When the user clicks "Load more"
    Then fetch is called with "cursor=c1" and the new tools are appended below the first

  Scenario: a row expands into the detail card
    Given /api/v1/radar/tools/orca returns a tool with note "agent orchestrator" and 1 sighting
    When the user clicks the "Orca" row
    Then the card shows "agent orchestrator" and the sighting's source
    And the card says "radar_mark"

  Scenario Outline: each non-ok state shows a clear notice
    Given /api/v1/radar returns state "<state>" with detail "<detail>"
    When the Radar page renders
    Then the notice contains "<text>"
    And no tool rows are rendered

    Examples:
      | state        | detail                 | text                          |
      | disabled     |                        | turned off                    |
      | unavailable  | ConnectError           | isn't responding              |
      | incompatible | schema_version 2       | doesn't match                 |

  Scenario: the SecondBrain API itself failing shows the unavailable notice
    Given fetch for /api/v1/radar rejects with a network error
    When the Radar page renders
    Then the notice contains "isn't responding"

  Scenario: a failed Radar stage shows a warning line
    Given state "ok" and health_ok false
    When the Radar page renders
    Then a warning mentions "last run had a failed stage"

  Scenario: third-party text is rendered as text, never HTML
    Given a sighting whose title is "<img src=x onerror=alert(1)>"
    When the detail card renders
    Then the literal text "<img src=x onerror=alert(1)>" is visible
    And the card contains no img element

  Scenario: a non-http sighting url is not linked
    Given a sighting whose url is "javascript:alert(1)"
    When the detail card renders
    Then no anchor has that href

  Scenario: an http sighting link opens safely
    Given a sighting whose url is "https://github.com/x/y"
    When the detail card renders
    Then its anchor has rel "noopener noreferrer nofollow" and target "_blank"

Feature: Radar line on the morning briefing and navigation

  Scenario: the brief shows the line as a link to /radar
    Given briefing.radar_line is "Radar: 2 new"
    When RadarLine renders
    Then a link to "/radar" with text "Radar: 2 new" is shown

  Scenario: no line renders nothing
    Given briefing.radar_line is null
    When RadarLine renders
    Then nothing is rendered

  Scenario: both navs link to /radar
    When Sidebar and MobileNav render
    Then each has a link to "/radar" labelled "Radar"
```

## Properties
- **The brief line is a pure function of the changes.** `format_radar_line(changes)` returns `None`
  exactly when every list is empty. Its numbers always sum to the total change count. Generator:
  Hypothesis over lists of `ChangeItem`s with arbitrary levels and lengths 0–20. Test:
  `tests/test_radar_line.py::test_radar_line_counts_sum_to_total`.
- **The client never raises.** For any response the mock returns (status codes 100–599, any bytes
  as the body, or any `httpx.TransportError`), each `RadarClient` method returns a `RadarResult`
  with a state in the four allowed values. Generator: Hypothesis over status, body and an
  exception choice. Test: `tests/test_radar_client.py::test_client_never_raises`.
- _No state machine:_ the client is stateless request/response, with no retries or sequences.

## Risks & Open Questions
- **PR #28 merge order.** PR #28 rewrites `api.ts`, `types.ts`, `FeedBlock.tsx`, `models.py` and
  `api/feed.py`, and adds vitest.
  - This spec touches only `models.py` (two fields appended to `BriefingResponse`) out of that
    list, plus the vitest files, taken byte-identical (Design §7).
  - If PR #28 changes its vitest files again before merging, re-sync them, or rebase once it
    lands.
- **Spec number.** PR #28 holds spec 009 and `main` doesn't yet, so this spec is 010 to avoid a
  collision.
- **Radar is young.** It was installed 2026-11-29, and its first `radar daily` run was in
  progress while this spec was drafted.
  - The backfill created about 5,900 discovered tools, so the list must stay notable-only, which
    is Radar's default.
  - The first week's line may read `17 new`. That's real, not a bug.
  - The 8-weekend keep-or-cut check for Radar could stop the service. Then this page reads
    `unavailable` until FEED-6 is removed. Cheap, but worth knowing.
- **Schema drift goes unnoticed until the fixture is refreshed.** The contract test checks the
  models against the committed copy, not against Radar's live file. Runtime validation catches
  real drift as `incompatible`, so nothing silently breaks. Refreshing the fixture is a manual
  step whenever Radar's schema changes.
- **Brief latency.** In the worst case, a hung Radar adds two 1.5 s timeouts (3 s) to a cold
  briefing load, once per 60-second cache window. That's acceptable for one user.
  - Open question: run the Radar calls concurrently with the vault scan? That's deferred unless
    the cold load is noticeably slow.
- **The digest now notifies on Radar-only days.** I chose this. If it turns out noisy, drop the
  count and keep only the segment.
- **Phone access.** The phone reaches SecondBrain over Tailscale, and SecondBrain reaches Radar on
  loopback. The phone never talks to Radar. No new exposure.

## Files
| File | Action | Note |
|---|---|---|
| `src/secondbrain/radar/__init__.py` | New | package marker |
| `src/secondbrain/radar/models.py` | New | pydantic mirrors of Radar v1 (`RadarHealth`, `RadarToolSummary`, `RadarToolDetail`, `RadarChangeItem`, `RadarChanges`, `RadarToolPage`), `RADAR_SCHEMA_VERSION`, `RadarState`, `RadarResult`, response models `RadarPageResponse`, `RadarToolResponse` |
| `src/secondbrain/radar/client.py` | New | `RadarClient` (health, list_tools, tool, changes_since), state mapping, `from_settings` |
| `src/secondbrain/radar/line.py` | New | `format_radar_line(changes)`, `radar_summary(settings, now)` |
| `src/secondbrain/api/radar.py` | New | `GET /api/v1/radar`, `GET /api/v1/radar/tools/{slug}` |
| `src/secondbrain/api/briefing.py` | Update | `radar_line`, `radar_changes` in the briefing; Radar digest segment and count |
| `src/secondbrain/models.py` | Update | `BriefingResponse.radar_line`, `BriefingResponse.radar_changes` |
| `src/secondbrain/config.py` | Update | `radar_enabled`, `radar_origin` (+ loopback validator) |
| `src/secondbrain/main.py` | Update | include the Radar router |
| `.env.example` | Update | `SECONDBRAIN_RADAR_ENABLED`, `SECONDBRAIN_RADAR_ORIGIN` |
| `tests/fixtures/radar/v1.schema.json` | New | committed copy of Radar's `docs/api/v1.schema.json` |
| `tests/test_radar_client.py` | New | client and never-raises property scenarios |
| `tests/test_radar_config.py` | New | origin setting scenarios |
| `tests/test_radar_contract.py` | New | contract scenarios |
| `tests/test_radar_api.py` | New | proxy route scenarios |
| `tests/test_radar_line.py` | New | brief line, briefing and digest scenarios, line property |
| `frontend/src/lib/radar.ts` | New | Radar types and fetchers |
| `frontend/src/app/(dashboard)/radar/page.tsx` | New | the Radar page |
| `frontend/src/components/radar/RadarTools.tsx` | New | filters, rows, Load more, detail card |
| `frontend/src/components/radar/RadarWeek.tsx` | New | "This week" section |
| `frontend/src/components/radar/RadarStateNotice.tsx` | New | non-ok state notice |
| `frontend/src/components/radar/RadarLine.tsx` | New | brief line link |
| `frontend/src/components/radar/Radar.test.tsx` | New | page, week, notice, detail and safety scenarios |
| `frontend/src/components/radar/RadarLine.test.tsx` | New | brief line scenarios |
| `frontend/src/components/layout/Nav.test.tsx` | New | both navs link to /radar |
| `frontend/src/components/briefing/MorningBriefing.tsx` | Update | render `RadarLine` below `FeedBlock` |
| `frontend/src/lib/types.ts` | Update | `BriefingResponse.radar_line`, `radar_changes` |
| `frontend/src/components/layout/Sidebar.tsx` | Update | `/radar` entry + `NAV_COLORS` |
| `frontend/src/components/layout/MobileNav.tsx` | Update | `/radar` entry in `moreItems` |
| `frontend/package.json` | Update | vitest tooling, byte-identical to PR #28 (Design §7) |
| `frontend/package-lock.json` | Update | byte-identical to PR #28 (Design §7) |
| `frontend/vitest.config.ts` | New | byte-identical to PR #28 (Design §7) |
| `docs/ROADMAP.md` | Update | FEED-6 status; solo/work tags note |
