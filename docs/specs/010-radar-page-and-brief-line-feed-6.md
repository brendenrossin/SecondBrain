---
id: '010'
title: Radar page and brief line (FEED-6)
project: second-brain
tier: standard
status: Review
version: 0.2.0
created: '2026-11-29'
updated: '2026-11-29'
tags: []
history:
- status: Draft
  date: '2026-11-29'
  note: created
- status: Review
  date: '2026-11-29'
  note: gate passed
- status: Draft
  date: '2026-11-29'
  note: gate passed
- status: Review
  date: '2026-11-29'
  note: gate passed
---
# 010 — Radar page and brief line (FEED-6)

> **v0.2.0 (2026-11-29): round-1 fixes.**
> - **Compatibility.** It now rests on the `/v1` path and response validation. `schema_version`
>   is Radar's DB migration level, so the pin is only `>= 1`.
> - **Brief window.** It covers the latest daily run, from `stages.fetch.last_run_at`, so a change
>   shows on one morning, not two.
> - **Loopback origin.** It's now parsed and compared by exact host.
> - **Status mapping.** It's complete and checks status before body. Partial failures have a rule.
> - **Levels.** They include `unknown`.
> - **Sighting titles.** They come from `untrusted.sightings[i]`.
> - **Test injection.** It goes through `get_radar_client` and `radar.line.make_client`, and Radar
>   is off by default.
> - **No Hypothesis.** It's replaced by exhaustive parametrized tests.
> - **`types.ts`.** It's no longer touched.
> - **Scenarios.** Many tester gaps are filled.
> - **Scope.** It stays the full page (Brent, 2026-11-29).

## Intent
Radar (`~/code/radar`, a separate service, ADR-011) now keeps one record per dev tool, harness,
add-on or technique that other engineers adopt. Each record has a maturity computed by code
(hot / rising / established / faded / unknown) and my own call (assess / trial / adopt / pass).
Today I can only see it through Radar's MCP tools in a Claude session, or in the weekly vault
digest. I want SecondBrain, my single UI, to show it in two places, so that I can browse it on
desktop or phone during the weekend review and notice new arrivals on weekday mornings without
opening a Claude session:
- a `/radar` page;
- one "new on the radar" line in the morning briefing.

SecondBrain stays a read-only window. It proxies Radar's local `/v1` read API and stores none of
Radar's data. When Radar is down, turned off or speaking a different API version, the page says
so plainly and the brief simply leaves the line out.

## Goals
1. Proxy Radar's `/v1` read API through SecondBrain's FastAPI with one small, typed client, pinned
   to Radar's v1 contract (the `/v1` path plus validated response shapes), so the browser and
   phone never reach Radar directly.
2. Show a `/radar` page that lists tools with maturity, my call and kind, filters by those three
   plus a text search, pages with "Load more", and expands a row into a detail card.
3. Show "This week" on the page, from Radar's change events for the last 7 days.
4. Add one line to the morning briefing, e.g. `Radar: 2 new · 1 → established`, covering Radar's
   latest daily run, and fold its count into the push digest.
5. Degrade to a clear state when Radar is disabled, unreachable or incompatible: the page shows
   which, and the briefing, digest and every other SecondBrain surface are unaffected.
6. Reach the page from both `Sidebar.tsx` and `MobileNav.tsx`.

## Non-Goals
- **Solo vs work tags.** Radar v1 has no tags. They arrive with Radar spec 002 (Haiku triage)
  as an additive `/v1` field, which this design tolerates (`extra="ignore"`). The page shows
  Radar's `kind` chip instead. Tracked in `docs/ROADMAP.md` (FEED-6 row) and Radar spec 002.
- **Setting my call from SecondBrain.** Radar's read API is GET-only by design (Radar spec 001,
  "Writes stay in MCP for v1"). I set calls with `radar_mark` in a Claude session. A write path
  would need a Radar spec first.
- **Rendering Radar's weekly digest.** The digest is a vault note (`Radar/Digests/YYYY-Www.md`),
  which SecondBrain already indexes. `/v1/digests/*` isn't used.
- **Storing, caching or indexing Radar data in SecondBrain.** No new table, file or store. The
  briefing's existing 60-second in-memory cache is the only reuse.
- **Changing Radar.** No Radar code changes. A real contract-version handshake (separate from
  `schema_version`, which is Radar's DB migration level) would need a Radar spec.
- **A Radar health dashboard.** Health decides the page state, gives a one-line warning when
  Radar's last run had a failed stage, and anchors the brief window. Nothing more.

## Design
```mermaid
flowchart LR
  subgraph RADAR["Radar (separate repo, unchanged)"]
    API["radar api · 127.0.0.1:8730 · GET /v1/*"]
  end
  subgraph SB["SecondBrain backend"]
    CFG["config.py (CHANGED) · radar_enabled=False · radar_origin (loopback-validated)"] --> CL
    CL["radar/client.py (NEW) · RadarClient · sync httpx · Host: 127.0.0.1 · no redirects · status-first mapping"]
    MOD["radar/models.py (NEW) · pydantic mirrors of v1 · Level incl. unknown · RadarResult"]
    CL --> MOD
    DEP["api/dependencies.py (CHANGED) · get_radar_client"] --> RAPI
    RAPI["api/radar.py (NEW) · GET /api/v1/radar · GET /api/v1/radar/tools/{slug} · _now() seam"] -->|to_thread| CL
    LINE["radar/line.py (NEW) · make_client · radar_summary · format_radar_line"] --> CL
    BR["api/briefing.py (CHANGED) · radar_line + radar_changes · digest segment"] -->|inside existing to_thread| LINE
  end
  CL -->|"GET /v1/health · /v1/tools · /v1/tools/{slug} · /v1/changes"| API
  subgraph UI["Next.js frontend"]
    LIB["lib/radar.ts (NEW) · types + fetchers + BriefingRadarFields"]
    PAGE["app/(dashboard)/radar/page.tsx (NEW) · notice · this week · filters · rows → detail card"]
    RL["components/radar/RadarLine.tsx (NEW) · line prop · on MorningBriefing (CHANGED)"]
    NAV["Sidebar.tsx + MobileNav.tsx (CHANGED) · /radar after Feed"]
  end
  PAGE --> LIB --> RAPI
  RL -->|"briefing.radar_line"| BR
```

**Key decisions**

1. **One sync client, run off the event loop.**
   - **Where it lives.** `secondbrain/radar/client.py` holds `RadarClient`, a thin wrapper over
     `httpx.Client`.
   - **Off the loop.** The briefing builder is already synchronous and runs in
     `asyncio.to_thread`. The Radar routes call client methods through
     `asyncio.to_thread(client.<method>, …)` too.
   - **Constructor.**
     `RadarClient(origin: str, *, enabled: bool, timeout: httpx.Timeout, transport: httpx.BaseTransport | None = None)`.
     Two factory presets:
     - `RadarClient.for_page(settings, transport=None)`: `httpx.Timeout(3.0, connect=1.0)`;
     - `RadarClient.for_brief(settings, transport=None)`: `httpx.Timeout(1.5)`.

     A hung Radar adds at most two 1.5 s waits to a cold briefing.
   - **Requests.** GET only, `follow_redirects=False`, header `Host: 127.0.0.1`.
   - **Origin.** `SECONDBRAIN_RADAR_ORIGIN`, default `http://127.0.0.1:8730`. A field validator
     parses it with `urllib.parse.urlsplit`. It accepts it only when all of these hold:
     - the scheme is `http` or `https`;
     - `hostname` is exactly `127.0.0.1` or `localhost` (case-insensitive);
     - there is no userinfo (`@`);
     - the path is empty or `/`, with no query and no fragment.

     The two errors are `radar_origin must be a loopback http(s) origin, got {value!r}` and
     `radar_origin must not have a path, got {value!r}`. The stored value has any trailing `/`
     removed.
   - **Default off.** `radar_enabled: bool = False`, matching `feed_enabled`: off by default so
     repo cloners aren't affected. Rollout turns it on in `.env`.
2. **Test injection, and no live Radar in tests.**
   - **Routes.** They take `client: Annotated[RadarClient, Depends(get_radar_client)]`. The
     `get_radar_client` dependency in `api/dependencies.py` returns
     `RadarClient.for_page(get_settings())`. Tests override it with a client on
     `httpx.MockTransport`.
   - **Briefing.** It calls `secondbrain.radar.line.make_client(settings)`, a module-level factory
     that returns `RadarClient.for_brief(settings)`. Tests patch it.
   - **Conftest.** A new autouse fixture in `tests/conftest.py` sets
     `SECONDBRAIN_RADAR_ENABLED=false` through `monkeypatch.setenv`. Existing briefing tests then
     never reach 127.0.0.1:8730, even when Brent's `.env` enables Radar.
3. **Compatibility is the `/v1` path plus validated shapes.**
   - **The path.** `/v1` pins the major version. A 404 on `/v1/health` means "not a v1 Radar", so
     the state is `incompatible`.
   - **`schema_version`.** It's Radar's SQLite `user_version` (its DB migration level), not a
     contract version. Radar spec 002 will raise it to 2 with additive `/v1` fields. SecondBrain
     requires `schema_version >= RADAR_MIN_SCHEMA_VERSION` (1). A higher value is `ok` and is
     logged once per process at INFO. A value below 1 is `incompatible`.
   - **Response models.** Every Radar response is parsed into pydantic models in
     `secondbrain/radar/models.py`, which mirror Radar's `docs/api/v1.schema.json`. They use
     `extra="ignore"`, so additive fields don't break anything.
     - `Level = Literal["hot", "rising", "established", "faded", "unknown"]` (nullable where Radar
       allows null).
     - `MyCall = Literal["assess", "trial", "adopt", "pass"]`.
     - `Kind = Literal["tool", "harness", "addon", "library", "technique", "talk", "other"]`.

     A missing or wrongly typed required field, or an unknown enum value, raises
     `ValidationError`, so the state is `incompatible` with the error's first location in the
     detail.
   - **Contract test.** It checks the models against a committed copy of the schema
     (`tests/fixtures/radar/v1.schema.json`):
     - its top-level `"version"` is `"v1"`;
     - every field each model requires is required in the matching definition;
     - JSON types are compatible;
     - every enum the models use equals the schema's enum.
4. **Status first, then body. One mapping, in the client, which never raises.** Every client
   method returns `RadarResult[T]` with fields `state`, `data: T | None` and
   `detail: str | None`. The mapping goes top to bottom, and the first match wins:

   | # | Condition | State | `detail` |
   |---|---|---|---|
   | 1 | `enabled` is false (no request is made) | `disabled` | `None` |
   | 2 | `httpx.TransportError` (connect, read, timeout, protocol) | `unavailable` | `"{ExceptionClass} at {origin}"` |
   | 3 | status 5xx | `unavailable` | `"HTTP {status} from {path}"` |
   | 4 | status 1xx or 3xx (redirects aren't followed) | `incompatible` | `"HTTP {status} from {path}"` |
   | 5 | status 404 on `/v1/tools/{slug}` after an `ok` health | `ok`, with `data=None` (the route turns it into a 404) | `"no radar tool {slug!r}"` |
   | 6 | status 400 on `/v1/tools` when a `cursor` was sent | `stale_cursor` (internal; the route turns it into a 422) | Radar's `error` text |
   | 7 | any other 4xx (including Radar's plain-text TrustedHost 400 and the 404 on `/v1/health`) | `incompatible` | `"HTTP {status} from {path}"` |
   | 8 | 2xx with a body that isn't JSON | `unavailable` | `"non-JSON body from {path}"` |
   | 9 | 2xx JSON that fails the model | `incompatible` | `"{path}: {first error loc} {msg}"` |
   | 10 | health 2xx with `schema_version < 1` | `incompatible` | `"schema_version {n}"` |
   | 11 | otherwise | `ok` | `None` |

   The data methods (`list_tools`, `tool`, `changes_since`) all call `health()` first. If it
   isn't `ok`, they return its result without requesting their own endpoint. The page notices
   are:
   - `disabled`: "Radar is turned off in SecondBrain (`SECONDBRAIN_RADAR_ENABLED`).";
   - `unavailable`: "Radar isn't responding ({detail}). Is `com.radar.api` running?";
   - `incompatible`: "Radar's API doesn't match what SecondBrain expects (v1): {detail}."
5. **Two proxy routes, shaped for the page. A Radar problem is never a SecondBrain 5xx.**
   - **`GET /api/v1/radar`** returns `RadarPageResponse`. Its query parameters are:
     - `maturity`: `Level`;
     - `status`: `MyCall`;
     - `kind`: `Kind`;
     - `q`: at most 100 characters;
     - `cursor`: at most 500 characters.

     Bad values get FastAPI's 422 and never reach Radar. The response fields are:
     - `state`, `detail` and `health_ok` (Radar's `ok`, false when its last run had a failed
       stage; null when the state isn't `ok`);
     - `tools` and `next_cursor`, from `/v1/tools?limit=50&…filters`;
     - `week: RadarChanges | None`, from `/v1/changes?since=<_now() − 7 days>`;
     - `week_detail: str | None`.

     The rules:
     - `week` is only fetched when there's no `cursor`.
     - **Partial failure.** If health is `ok` and `/v1/tools` fails, the response takes the
       failing state, with `tools=[]` and `week=null`, and `/v1/changes` isn't called. If health
       and tools succeed and `/v1/changes` fails, the state stays `ok` with the tools, `week` is
       null, and `week_detail` holds the failure detail. The page then shows "This week couldn't
       be loaded".
     - **Stale cursor.** It becomes SecondBrain's 422, `radar list changed; reload the page`.
     - **Clock seam.** `_now()` in `secondbrain.api.radar` returns `datetime.now(UTC)`, and tests
       patch it. `since` is sent as `%Y-%m-%dT%H:%M:%SZ`, which Radar's `parse_since` accepts.
   - **`GET /api/v1/radar/tools/{slug}`** returns `RadarToolResponse` (`state`, `detail`,
     `tool: RadarToolDetail | None`).
     - The slug must match `^[^\W_][\w-]{0,199}$`. That's unicode-aware like Radar's slugify, and
       it excludes a leading `.` or `_`, `/`, `%`-decoded separators and anything over 200
       characters. Anything else is 422, and Radar gets no request.
     - The slug is sent `urllib.parse.quote(slug, safe="")`-encoded.
     - Any non-`ok` state is 200 with `tool=null`.
     - An unknown slug is HTTP 404 `no radar tool '{slug}'`.
6. **The brief line covers Radar's latest daily run, never fatally.**
   - `radar_summary(settings, now)` lives in `secondbrain/radar/line.py` and returns
     `(line | None, count)`. `_build_briefing` calls it with `datetime.now(UTC)`. It:
     1. builds a client with `make_client(settings)`;
     2. calls `health()`;
     3. takes `since = stages["fetch"].last_run_at`, the start of Radar's latest daily run.
        Change events from that run (`new` from notability at fetch/resolve, maturity events
        later) all carry `at >= since`.
     4. calls `changes_since(since)` and formats the result.
   - A brief opened twice a day, or on two mornings before the next run, therefore never counts
     one run's changes twice, and each run's changes notify once.
   - Any non-`ok` state, a missing fetch run, a fetch run older than 48 hours (Radar has stalled,
     so don't repeat stale news), or a failed changes call gives `(None, 0)` and one WARNING log.
     It never raises.
   - **`format_radar_line(changes) -> tuple[str | None, int]`** is pure. Segments are joined with
     ` · ` after `Radar: `, in this fixed order:
     1. `N new`;
     2. jumps grouped by `to_level` in Level order (hot, rising, established, faded, unknown, with
        null counted as unknown), as `N → <level>`;
     3. `N buzzing`;
     4. `N revived`;
     5. `N faded`.

     `count` is the sum of all five lists. It's `None` when count is 0. The numbers in the line
     always sum to `count`.
   - **Briefing fields.** `BriefingResponse` gains `radar_line: str | None = None` and
     `radar_changes: int = 0`. The existing 60-second briefing cache covers both.
   - **Digest.** It gets a `N on Radar` segment after every feed segment, including `N more`, and
     `count` includes `radar_changes`. Because the window is per run, a Radar-only day notifies
     once.
7. **Frontend: separate files, so PR #28 merges cleanly.**
   - **`frontend/src/lib/radar.ts`** holds the Radar types and fetchers, plus
     `type BriefingRadarFields = { radar_line?: string | null; radar_changes?: number }`.
     `MorningBriefing` reads `(data as BriefingResponse & BriefingRadarFields).radar_line`, so
     `types.ts` and `api.ts` (both rewritten by PR #28) aren't touched. Fetchers use
     `/api/v1/radar…` only, with a 30-second timeout.
   - **The page** (`app/(dashboard)/radar/page.tsx`), top to bottom:
     1. the state notice, with the detail text, when the state isn't `ok`, or when the
        SecondBrain call itself fails (a rejected fetch or a non-2xx is shown as
        `unavailable`);
     2. a warning, "Radar's last run had a failed stage", when `health_ok` is false;
     3. "This week", grouped New / Jumps / Buzz / Revived / Faded (hidden when every list is
        empty; "This week couldn't be loaded" when `week_detail` is set);
     4. filters: maturity chips (the five levels), my-call chips (four), a kind dropdown, and a
        search box submitted on Enter (no debounce). Changing any filter replaces the rows and
        drops the cursor;
     5. tool rows, with "Load more" only while `next_cursor` is non-null; Load more appends.
   - **Rows** show the name, a kind chip (or "—"), a maturity chip ("unknown" for both null and
     `"unknown"`), a my-call chip (or "—"), stars with the 7-day delta, and last seen.
   - **Clicking a row** toggles a detail card from `/api/v1/radar/tools/{slug}`. It shows:
     - the note and aliases;
     - maturity history and my-call history;
     - the 10 most recent sightings, newest first by `seen_at`. Each has a date, `source_id`, a
       link, and a title from `untrusted.sightings[i]`, matched by index as Radar builds it;
     - other `untrusted` fields as plain text under "From sources";
     - a footnote, "Set my call with `radar_mark` in a Claude session".

     If the detail call returns 404 or a non-`ok` state, the card shows "Couldn't load details:
     {detail}".
   - **Third-party text is data.**
     - Every Radar string is rendered as a React text node. No file under `components/radar/`
       contains `dangerouslySetInnerHTML`, and a static test checks this.
     - An `href` is rendered only for URLs matching `^https?://`, with
       `rel="noopener noreferrer nofollow"` and `target="_blank"`. Anything else is plain text.
   - **`RadarLine.tsx`** takes `line: string | null`. It renders a link to `/radar` with that text,
     or nothing. It's mounted on `MorningBriefing` directly below `<FeedBlock />`.
   - **Nav.** A `/radar` entry with lucide's `Radar` icon goes right after Feed in Sidebar's
     `toolsNavItems` (with a `NAV_COLORS` entry) and in MobileNav's `moreItems`.
8. **Vitest comes from PR #28, byte-identical.**
   - `main` has no frontend test runner. PR #28 adds vitest.
   - If PR #28 has merged when the build reaches the frontend, rebase onto `main`.
   - Otherwise, take PR #28's exact `frontend/package.json`, `frontend/package-lock.json` and
     `frontend/vitest.config.ts` (from `origin/feat/006-feed-2-slice-1`) in one commit. Git then
     sees identical changes on both sides and merges cleanly. Check this with
     `git diff origin/feat/006-feed-2-slice-1 -- <those files>`, which must be empty.
   - Add no other frontend dependency.
   - The backend needs no new dependency. Hypothesis (also added by PR #28) isn't used, and
     parametrized tests cover the two invariants instead (see Properties).

## Acceptance Criteria
```gherkin
Feature: Radar client (secondbrain/radar/client.py), tested with httpx.MockTransport

  Scenario: healthy v1 Radar returns parsed tools
    Given a mock Radar whose /v1/health returns ok true and schema_version 1
    And whose /v1/tools returns one tool "orca" with maturity "hot"
    When RadarClient.list_tools() is called
    Then the result state is "ok"
    And the result data has one tool with slug "orca" and maturity "hot"

  Scenario: a literal "unknown" maturity parses
    Given a healthy mock Radar whose /v1/tools returns a tool with maturity "unknown"
    When RadarClient.list_tools() is called
    Then the result state is "ok"

  Scenario: every request uses GET, Host 127.0.0.1 and the filters
    Given a mock Radar that records requests
    When RadarClient.list_tools(maturity="hot", q="mcp") is called
    Then every recorded request is a GET with header Host "127.0.0.1"
    And the /v1/tools request has query maturity=hot, q=mcp, limit=50

  Scenario: a redirect is not followed
    Given a mock Radar whose /v1/health returns 302 with Location "https://example.com/"
    When RadarClient.health() is called
    Then the result state is "incompatible"
    And the result detail contains "HTTP 302"
    And every recorded request host is "127.0.0.1"

  Scenario: Radar is down
    Given a mock transport that raises httpx.ConnectError
    When RadarClient.list_tools() is called
    Then the result state is "unavailable"
    And the result detail contains "ConnectError" and "127.0.0.1:8730"
    And no exception is raised

  Scenario: Radar times out
    Given a mock transport that raises httpx.ReadTimeout
    When RadarClient.changes_since(since) is called
    Then the result state is "unavailable"
    And no exception is raised

  Scenario: a 5xx is unavailable
    Given a mock Radar whose /v1/health returns 503 with {"error": "store error: OperationalError"}
    When RadarClient.health() is called
    Then the result state is "unavailable"
    And the result detail contains "HTTP 503"

  Scenario: a 200 with a non-JSON body is unavailable
    Given a mock Radar whose /v1/health returns 200 with body "not json at all"
    When RadarClient.health() is called
    Then the result state is "unavailable"
    And the result detail contains "non-JSON"

  Scenario Outline: other 4xx statuses are incompatible, judged by status before body
    Given a mock Radar whose /v1/health returns <status> with a plain-text body
    When RadarClient.health() is called
    Then the result state is "incompatible"
    And the result detail contains "HTTP <status>"

    Examples:
      | status |
      | 400    |
      | 403    |
      | 404    |
      | 422    |

  Scenario Outline: health gates every data method
    Given a mock Radar whose /v1/health returns <health>
    When RadarClient.<method> is called
    Then the result state is "<state>"
    And the <endpoint> endpoint was not requested

    Examples:
      | health                  | method          | endpoint      | state        |
      | 404                     | list_tools()    | /v1/tools     | incompatible |
      | 404                     | tool("orca")    | /v1/tools/orca | incompatible |
      | 404                     | changes_since() | /v1/changes   | incompatible |
      | schema_version 0        | list_tools()    | /v1/tools     | incompatible |
      | schema_version 0        | tool("orca")    | /v1/tools/orca | incompatible |
      | schema_version 0        | changes_since() | /v1/changes   | incompatible |

  Scenario: a newer schema_version is still compatible
    Given a mock Radar whose /v1/health returns schema_version 2
    When RadarClient.list_tools() is called
    Then the result state is "ok"

  Scenario: a response missing a required field is incompatible
    Given a healthy mock Radar whose /v1/tools returns a tool without "slug"
    When RadarClient.list_tools() is called
    Then the result state is "incompatible"
    And the result detail contains "slug"

  Scenario: an unknown enum value is incompatible
    Given a healthy mock Radar whose /v1/tools returns a tool with maturity "lukewarm"
    When RadarClient.list_tools() is called
    Then the result state is "incompatible"
    And the result detail contains "maturity"

  Scenario: an additive Radar field is ignored
    Given a healthy mock Radar whose /v1/tools tool carries an extra field "tags"
    When RadarClient.list_tools() is called
    Then the result state is "ok"

  Scenario: a stale cursor is reported as such
    Given a healthy mock Radar whose /v1/tools returns 400 {"error": "bad cursor 'zz'"} when a cursor is sent
    When RadarClient.list_tools(cursor="zz") is called
    Then the result state is "stale_cursor"

  Scenario: disabled Radar makes no network call
    Given a RadarClient built with enabled false on a recording transport
    When list_tools(), tool("orca"), changes_since(since) and health() are called
    Then each result state is "disabled"
    And the transport received no request

  Scenario: timeouts per purpose
    When RadarClient.for_page(settings) and RadarClient.for_brief(settings) are built
    Then the page client's httpx timeout is read 3.0 and connect 1.0
    And the brief client's httpx timeout is 1.5 for connect, read, write and pool

Feature: Radar origin setting (config.py)

  Scenario: the default origin is loopback and Radar is off by default
    Given no SECONDBRAIN_RADAR_* variables
    Then Settings().radar_origin is "http://127.0.0.1:8730"
    And Settings().radar_enabled is false

  Scenario Outline: loopback origins are accepted
    Given SECONDBRAIN_RADAR_ORIGIN is "<origin>"
    Then Settings().radar_origin is "<stored>"

    Examples:
      | origin                   | stored                  |
      | http://localhost:8730    | http://localhost:8730   |
      | https://127.0.0.1:8730   | https://127.0.0.1:8730  |
      | http://127.0.0.1:8730/   | http://127.0.0.1:8730   |

  Scenario Outline: non-loopback and lookalike origins are refused
    Given SECONDBRAIN_RADAR_ORIGIN is "<origin>"
    When Settings() is constructed
    Then a pydantic ValidationError is raised whose message contains "radar_origin must be a loopback"

    Examples:
      | origin                          |
      | http://radar.example.com:8730   |
      | http://127.0.0.1@evil.com:8730  |
      | http://127.0.0.1.evil.com:8730  |
      | http://localhost.evil.com:8730  |
      | ftp://127.0.0.1:8730            |

  Scenario: an origin with a path is refused
    Given SECONDBRAIN_RADAR_ORIGIN is "http://127.0.0.1:8730/v1"
    When Settings() is constructed
    Then a pydantic ValidationError is raised whose message contains "radar_origin must not have a path"

Feature: Radar contract (tests/fixtures/radar/v1.schema.json)

  Scenario: SecondBrain's models match the pinned schema
    Given the committed copy of Radar's v1.schema.json
    Then its top-level "version" is "v1"
    And every required field of RadarToolSummary, RadarToolDetail, RadarChangeItem, RadarChanges, RadarToolPage and RadarHealth is required in the matching schema definition
    And each of those fields' JSON types is compatible with the schema's
    And the Level, MyCall and Kind values equal the schema's enums

  Scenario: a removed required field fails the contract check
    Given a copy of the schema with "slug" removed from ToolSummary.required
    When the contract check runs against it
    Then it reports "ToolSummary.slug"

  Scenario: a type drift fails the contract check
    Given a copy of the schema with ToolSummary.stars typed "string"
    When the contract check runs against it
    Then it reports "ToolSummary.stars"

  Scenario: an enum drift fails the contract check
    Given a copy of the schema with "lukewarm" added to the maturity enum
    When the contract check runs against it
    Then it reports "maturity"

Feature: Radar proxy routes (api/radar.py), client injected via get_radar_client

  Scenario: the page payload on a healthy Radar
    Given a healthy mock Radar with 2 tools and 1 "new" change this week
    When GET /api/v1/radar is requested
    Then the response is 200 with state "ok", 2 tools and health_ok true
    And week.new has 1 tool and week_detail is null

  Scenario: the week window is the last 7 days
    Given _now() returns 2026-11-29T12:00:00Z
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

  Scenario Outline: bad query values are rejected before reaching Radar
    When GET /api/v1/radar?<query> is requested
    Then the response is 422
    And Radar received no request

    Examples:
      | query               |
      | maturity=lukewarm   |
      | status=maybe        |
      | kind=gadget         |
      | q=<101 characters>  |

  Scenario: a 100-character search is accepted
    When GET /api/v1/radar with q of exactly 100 characters is requested
    Then the response is 200

  Scenario: disabled Radar
    Given a client built with enabled false
    When GET /api/v1/radar is requested
    Then the response is 200 with state "disabled", tools [] and week null
    And the transport received no request

  Scenario: Radar down gives a 200 with the state, not a 5xx
    Given a mock transport that raises httpx.ConnectError
    When GET /api/v1/radar is requested
    Then the response is 200 with state "unavailable", tools [] and week null
    And the detail contains "ConnectError"

  Scenario: Radar incompatible gives a 200 with the state
    Given a mock Radar whose /v1/health returns 404
    When GET /api/v1/radar is requested
    Then the response is 200 with state "incompatible" and a detail containing "HTTP 404"

  Scenario: tools failing after a good health takes the failing state
    Given a healthy mock Radar whose /v1/tools returns 503
    When GET /api/v1/radar is requested
    Then the response is 200 with state "unavailable", tools [] and week null
    And Radar did not receive /v1/changes

  Scenario: changes failing after good tools keeps the tools
    Given a healthy mock Radar with 2 tools whose /v1/changes returns invalid JSON
    When GET /api/v1/radar is requested
    Then the response is 200 with state "ok" and 2 tools
    And week is null and week_detail contains "non-JSON"

  Scenario: a failed Radar stage is a warning, not a failure
    Given a mock Radar whose /v1/health returns ok false, with 2 tools and 1 new change
    When GET /api/v1/radar is requested
    Then the response state is "ok", health_ok is false, there are 2 tools and week.new has 1 tool

  Scenario: a stale cursor is SecondBrain's 422
    Given a healthy mock Radar whose /v1/tools returns 400 when cursor "zz" is sent
    When GET /api/v1/radar?cursor=zz is requested
    Then the response is 422 with detail "radar list changed; reload the page"

  Scenario: tool detail
    Given a healthy mock Radar with tool "orca"
    When GET /api/v1/radar/tools/orca is requested
    Then the response is 200 with state "ok" and tool.slug "orca"

  Scenario: tool detail for an unknown slug
    Given a healthy mock Radar whose /v1/tools/nope returns 404 {"error": "no tool 'nope'"}
    When GET /api/v1/radar/tools/nope is requested
    Then the response is 404 with detail "no radar tool 'nope'"

  Scenario: tool detail when Radar is down
    Given a mock transport that raises httpx.ConnectError
    When GET /api/v1/radar/tools/orca is requested
    Then the response is 200 with state "unavailable" and tool null

  Scenario: tool detail with an invalid body
    Given a healthy mock Radar whose /v1/tools/orca body lacks "slug"
    When GET /api/v1/radar/tools/orca is requested
    Then the response is 200 with state "incompatible" and tool null

  Scenario Outline: bad slugs are rejected before reaching Radar
    When GET /api/v1/radar/tools/<raw path segment> is requested
    Then the response is 422
    And Radar received no request

    Examples:
      | raw path segment     |
      | %2E%2E               |
      | a%2Fb                |
      | .hidden              |
      | _x                   |
      | <201 × "a">          |

  Scenario: a unicode slug is quoted, not rejected
    When GET /api/v1/radar/tools/café is requested
    Then Radar received a request for raw path "/v1/tools/caf%C3%A9"

  Scenario: the routes run the client off the event loop
    Given secondbrain.api.radar.asyncio.to_thread is patched with a recording wrapper
    When GET /api/v1/radar is requested
    Then to_thread was called with a bound RadarClient method

Feature: Radar line in the briefing and digest

  Scenario: the line covers the latest daily run
    Given now is 2026-11-29T16:00:00Z
    And a healthy mock Radar whose health stages.fetch.last_run_at is "2026-11-29T14:30:00Z"
    And whose /v1/changes returns 2 new, 1 jump to "established" and 1 faded
    When radar_summary(settings, now) is called
    Then it returns ("Radar: 2 new · 1 → established · 1 faded", 4)
    And Radar received /v1/changes with since "2026-11-29T14:30:00Z"

  Scenario: the same run is not counted on the next morning before the next run
    Given now is 2026-11-30T14:00:00Z
    And the latest fetch run is still "2026-11-29T14:30:00Z"
    When radar_summary(settings, now) is called
    Then Radar received /v1/changes with since "2026-11-29T14:30:00Z"
    And the window does not include any earlier run

  Scenario: a stalled Radar shows no line
    Given now is 2026-12-02T16:00:00Z and the latest fetch run is "2026-11-29T14:30:00Z"
    When radar_summary(settings, now) is called
    Then it returns (None, 0)
    And /v1/changes was not requested

  Scenario: no fetch run yet shows no line
    Given a healthy mock Radar whose stages.fetch.last_run_at is null
    When radar_summary(settings, now) is called
    Then it returns (None, 0)

  Scenario: changes failing after a good health shows no line
    Given a healthy mock Radar whose /v1/changes returns 503
    When radar_summary(settings, now) is called
    Then it returns (None, 0)
    And no exception is raised

  Scenario: a failed stage still produces a line
    Given a mock Radar whose health is ok false with a recent fetch run and 1 new change
    When radar_summary(settings, now) is called
    Then it returns ("Radar: 1 new", 1)

  Scenario: the full segment order
    Given changes with 1 new, 1 jump to "rising", 1 buzz, 1 revived and 1 faded
    When format_radar_line is called
    Then it returns ("Radar: 1 new · 1 → rising · 1 buzzing · 1 revived · 1 faded", 5)

  Scenario: jumps are grouped by target level in Level order
    Given changes with jumps to "established", "hot", "established", one to null, and 1 buzz
    When format_radar_line is called
    Then it returns ("Radar: 1 → hot · 2 → established · 1 → unknown · 1 buzzing", 5)

  Scenario: no changes means no line
    Given changes with every list empty
    When format_radar_line is called
    Then it returns (None, 0)

  Scenario: the briefing carries the line
    Given radar.line.make_client is patched to a healthy mock with 2 new changes in the latest run
    When GET /api/v1/briefing is requested
    Then radar_line is "Radar: 2 new" and radar_changes is 2

  Scenario: Radar down leaves the briefing intact
    Given the fixture vault and radar.line.make_client patched to a ConnectError transport
    When GET /api/v1/briefing is requested
    Then the response is 200
    And radar_line is null and radar_changes is 0
    And every non-radar field equals the same briefing built with radar_enabled false
    And no exception is raised

  Scenario: Radar disabled makes no call from the briefing
    Given settings with radar_enabled false and a recording transport
    When GET /api/v1/briefing is requested
    Then radar_line is null
    And the transport received no request

  Scenario: the digest puts Radar after the feed segments
    Given a briefing with 1 overdue task, feed_counts {"ai": 2, "general": 1} and radar_changes 3
    When the digest is built
    Then the body is "1 overdue · 2 AI updates · 1 more · 3 on Radar"
    And count is 7

  Scenario: the digest with Radar only
    Given a briefing with no tasks, no feed items and radar_changes 3
    When the digest is built
    Then the body is "3 on Radar" and count is 3

  Scenario: the digest stays all-clear without Radar changes
    Given a briefing with no tasks, no feed items and radar_changes 0
    When the digest is built
    Then the body is "All clear — nothing needs attention." and count is 0

Feature: Radar page (frontend, vitest + Testing Library, fetch mocked)

  Scenario: the page lists tools with their chips
    Given /api/v1/radar returns state "ok" with tool "Orca" (kind harness, maturity hot, my_call trial)
    When the Radar page renders
    Then a row shows "Orca", "harness", "hot" and "trial"

  Scenario: null values render as placeholders
    Given a tool with maturity null, my_call null and kind null
    When the Radar page renders
    Then its row shows "unknown", "—" and "—"

  Scenario: "This week" groups the week's changes
    Given week has 1 new tool "Herder" and 1 jump of "Orca" to "established"
    When the Radar page renders
    Then a "This week" section shows "Herder" under New and "Orca → established" under Jumps

  Scenario: an empty week hides the section
    Given week has every list empty
    When the Radar page renders
    Then no "This week" heading is present

  Scenario: a failed week shows a short notice and the tools
    Given state "ok", 1 tool, week null and week_detail "non-JSON body from /v1/changes"
    When the Radar page renders
    Then "This week couldn't be loaded" is shown and the tool row is shown

  Scenario Outline: each filter control refetches with its parameter
    When the user <action>
    Then fetch is called with a URL containing "<param>" and no "cursor"

    Examples:
      | action                                  | param           |
      | clicks the "rising" maturity chip        | maturity=rising |
      | clicks the "trial" my-call chip          | status=trial    |
      | selects "harness" in the kind select     | kind=harness    |
      | types "mcp" in search and presses Enter  | q=mcp           |

  Scenario: Load more appends the next page
    Given the first response has 1 tool and next_cursor "c1"
    When the user clicks "Load more"
    Then fetch is called with "cursor=c1"
    And the second page's tools appear below the first

  Scenario: changing a filter after Load more replaces the rows
    Given two pages are loaded
    When the user clicks the "hot" maturity chip
    Then only the new response's rows are shown

  Scenario: no Load more without a cursor
    Given the response has next_cursor null
    When the Radar page renders
    Then there is no "Load more" button

  Scenario: a row expands into the detail card
    Given /api/v1/radar/tools/orca returns a tool with note "agent orchestrator", alias "orca-ai", one maturity history entry, one my-call history entry and 1 sighting with source "hn" and untrusted title "Show HN: Orca"
    When the user clicks the "Orca" row
    Then the card shows "agent orchestrator", "orca-ai", the history entries, "hn" and "Show HN: Orca"
    And the card says "radar_mark"

  Scenario: the card shows the 10 newest sightings
    Given a tool detail with 12 sightings on distinct dates
    When the detail card renders
    Then exactly 10 sightings are shown, newest first

  Scenario: the card when details fail
    Given /api/v1/radar/tools/orca returns 404 {"detail": "no radar tool 'orca'"}
    When the user clicks the "Orca" row
    Then the card shows "Couldn't load details" and "no radar tool 'orca'"

  Scenario Outline: each non-ok state shows a clear notice with its detail
    Given /api/v1/radar returns state "<state>" with detail "<detail>"
    When the Radar page renders
    Then the notice contains "<text>" and "<detail>"
    And no tool rows are rendered

    Examples:
      | state        | detail                         | text              |
      | disabled     |                                | turned off        |
      | unavailable  | ConnectError at 127.0.0.1:8730 | isn't responding  |
      | incompatible | HTTP 404 from /v1/health       | doesn't match     |

  Scenario Outline: SecondBrain failing shows the unavailable notice
    Given fetch for /api/v1/radar <failure>
    When the Radar page renders
    Then the notice contains "isn't responding"

    Examples:
      | failure                    |
      | rejects with a TypeError   |
      | returns HTTP 500           |

  Scenario: a failed Radar stage shows a warning line
    Given state "ok" and health_ok false
    When the Radar page renders
    Then a warning mentions "last run had a failed stage"

  Scenario: third-party text is rendered as text, never HTML
    Given a tool whose name, note, an alias, an untrusted sighting title and an untrusted field each contain "<img src=x onerror=alert(1)>"
    When the page and the detail card render
    Then the literal text "<img src=x onerror=alert(1)>" is visible
    And the document contains no img element

  Scenario: no raw HTML injection in the Radar components
    Given every file under frontend/src/components/radar/ and frontend/src/app/(dashboard)/radar/
    Then none contains "dangerouslySetInnerHTML"

  Scenario: a non-http sighting url is not linked
    Given a sighting whose url is "javascript:alert(1)"
    When the detail card renders
    Then no anchor has that href

  Scenario: an http sighting link opens safely
    Given a sighting whose url is "https://github.com/x/y"
    When the detail card renders
    Then its anchor has rel "noopener noreferrer nofollow" and target "_blank"

  Scenario: the browser only talks to SecondBrain
    Given every fetch issued by lib/radar.ts in the tests above
    Then each URL starts with "/api/v1/radar"
    And none contains "8730"

Feature: Radar line on the morning briefing and navigation

  Scenario: the line is a link to /radar
    Given RadarLine with line "Radar: 2 new"
    When it renders
    Then a link to "/radar" with text "Radar: 2 new" is shown

  Scenario: no line renders nothing
    Given RadarLine with line null
    When it renders
    Then the container is empty

  Scenario: MorningBriefing mounts the line
    Given /api/v1/briefing returns a briefing with radar_line "Radar: 2 new"
    When MorningBriefing renders
    Then a link to "/radar" with text "Radar: 2 new" is shown

  Scenario: Sidebar links to /radar after Feed
    When Sidebar renders
    Then a link to "/radar" labelled "Radar" directly follows the "Feed" link

  Scenario: MobileNav links to /radar after Feed under More
    When MobileNav renders and the user opens "More"
    Then a link to "/radar" labelled "Radar" directly follows the "Feed" link
    And "/radar" is not among the primary tabs
```

## Properties
_Covered by exhaustive parametrized tests instead of Hypothesis. Hypothesis isn't on `main`; PR #28
adds it, and this branch doesn't couple to that. The input spaces are small and finite:_
- **The line's numbers sum to its count, and it's None exactly when the count is 0.** Checked
  over every combination of 0–2 items in each of the five lists, with jumps' `to_level` drawn
  from all five levels plus null: `tests/test_radar_line.py::test_line_counts_sum_to_total`
  (parametrized).
- **The client never raises.** Checked for every status in {100, 101, 200, 204, 301, 302, 304,
  400, 403, 404, 409, 422, 429, 500, 502, 503, 504, 599} × bodies {valid JSON, `{}`, `[]`,
  `"<html>"`, empty, invalid UTF-8} × each of the four methods, plus each of `ConnectError`,
  `ReadTimeout`, `RemoteProtocolError` and `ReadError`. Every call returns a `RadarResult` whose
  state is one of `ok`, `disabled`, `unavailable`, `incompatible` or `stale_cursor`:
  `tests/test_radar_client.py::test_client_never_raises` (parametrized).
- _No state machine:_ the client is stateless request/response, with no retries or sequences.

## Risks & Open Questions
- **PR #28 merge order.** PR #28 rewrites `api.ts`, `types.ts`, `FeedBlock.tsx`, `models.py` and
  `api/feed.py`, and adds vitest and Hypothesis.
  - From that list, this spec touches only `models.py` (two fields appended to
    `BriefingResponse`, away from PR #28's additions), plus the vitest files, taken
    byte-identical (Design §8).
  - `MorningBriefing.tsx`, `Sidebar.tsx` and `MobileNav.tsx` aren't in PR #28 (checked with
    `git diff --stat` on 2026-11-29). If PR #28 changes its vitest files again before merging,
    re-sync them, or rebase once it lands.
- **Spec number.** PR #28 holds spec 009 and `main` doesn't yet, so this spec is 010 to avoid a
  collision.
- **The brief window trusts Radar's run bookkeeping.** It uses `stages.fetch.last_run_at`.
  - **Manual runs.** A `radar fetch` run by hand moves the anchor, so a manual run in the
    afternoon hides that morning's changes from a later brief. That's acceptable: by then I've
    seen them in the session I ran it from.
  - **MCP events.** `radar_add`/`radar_alias` produce `new` events between runs. An event after
    the latest fetch run shows in today's line. An event before the latest fetch run is outside
    the window: missed by the line, but still in the week view and the digest.
- **Radar is young.** It was installed 2026-11-29, and its first `radar daily` run was in
  progress while this spec was drafted.
  - There are 334 notable tools, so the list must stay notable-only (Radar's default) and paged.
  - Every maturity is null until the maturity stage has run twice (two-run confirmation), so the
    first days show "unknown" everywhere. That's real, not a bug.
  - Radar's 8-weekend keep-or-cut check could stop the service. Then this page reads
    `unavailable` until FEED-6 is removed. Brent chose the full page anyway (2026-11-29).
- **Schema drift goes unnoticed until the fixture is refreshed.** The contract test checks the
  models against the committed copy, not against Radar's live file. Runtime validation catches
  real drift as `incompatible`, so nothing silently breaks. Refreshing the fixture is a manual
  step whenever Radar's schema changes.
- **One bad tool row hides the whole list.** Validation is all-or-nothing per response. If Radar
  ever emits one invalid row, the page goes `incompatible` rather than dropping that row. I chose
  this on purpose: a contract break should be loud, not partial.
- **Brief latency.** In the worst case, a hung Radar adds 3 s to a cold briefing load, once per
  60-second cache window. That's acceptable for one user.
- **The digest now notifies on Radar-only days,** once per Radar run. If that turns out noisy,
  drop the count and keep only the segment. Recorded as an ADR at approval.

## Files
| File | Action | Note |
|---|---|---|
| `src/secondbrain/radar/__init__.py` | New | package marker |
| `src/secondbrain/radar/models.py` | New | v1 mirrors (`RadarHealth`, `RadarStageHealth`, `RadarToolSummary`, `RadarToolDetail`, `RadarSighting`, `RadarChangeItem`, `RadarChanges`, `RadarToolPage`), `Level`/`MyCall`/`Kind`, `RADAR_MIN_SCHEMA_VERSION`, `RadarState`, `RadarResult`, `RadarPageResponse`, `RadarToolResponse` |
| `src/secondbrain/radar/client.py` | New | `RadarClient` (`health`, `list_tools`, `tool`, `changes_since`), `for_page`/`for_brief`, status-first mapping |
| `src/secondbrain/radar/contract.py` | New | `check_contract(schema) -> list[str]` used by the contract test |
| `src/secondbrain/radar/line.py` | New | `make_client`, `radar_summary`, `format_radar_line` |
| `src/secondbrain/api/radar.py` | New | `GET /api/v1/radar`, `GET /api/v1/radar/tools/{slug}`, `_now()` |
| `src/secondbrain/api/dependencies.py` | Update | `get_radar_client` |
| `src/secondbrain/api/briefing.py` | Update | `radar_line`, `radar_changes`; digest segment and count |
| `src/secondbrain/models.py` | Update | `BriefingResponse.radar_line`, `BriefingResponse.radar_changes` |
| `src/secondbrain/config.py` | Update | `radar_enabled=False`, `radar_origin` + validator |
| `src/secondbrain/main.py` | Update | include the Radar router |
| `.env.example` | Update | `SECONDBRAIN_RADAR_ENABLED`, `SECONDBRAIN_RADAR_ORIGIN` |
| `tests/conftest.py` | Update | autouse fixture: Radar off in every test |
| `tests/fixtures/radar/v1.schema.json` | New | committed copy of Radar's `docs/api/v1.schema.json` |
| `tests/test_radar_client.py` | New | client scenarios + never-raises table |
| `tests/test_radar_config.py` | New | origin setting scenarios |
| `tests/test_radar_contract.py` | New | contract scenarios |
| `tests/test_radar_api.py` | New | proxy route scenarios |
| `tests/test_radar_line.py` | New | line, window, briefing and digest scenarios + sum table |
| `frontend/src/lib/radar.ts` | New | Radar types, fetchers, `BriefingRadarFields` |
| `frontend/src/app/(dashboard)/radar/page.tsx` | New | the Radar page |
| `frontend/src/components/radar/RadarTools.tsx` | New | filters, rows, Load more, detail card |
| `frontend/src/components/radar/RadarWeek.tsx` | New | "This week" section |
| `frontend/src/components/radar/RadarStateNotice.tsx` | New | non-ok state notice |
| `frontend/src/components/radar/RadarLine.tsx` | New | brief line link |
| `frontend/src/components/radar/Radar.test.tsx` | New | page, week, filters, card, notice and safety scenarios |
| `frontend/src/components/radar/RadarLine.test.tsx` | New | RadarLine + MorningBriefing mount scenarios |
| `frontend/src/components/layout/Nav.test.tsx` | New | both navs link to /radar after Feed |
| `frontend/src/components/briefing/MorningBriefing.tsx` | Update | render `RadarLine` below `FeedBlock` |
| `frontend/src/components/layout/Sidebar.tsx` | Update | `/radar` entry + `NAV_COLORS` |
| `frontend/src/components/layout/MobileNav.tsx` | Update | `/radar` entry in `moreItems` |
| `frontend/package.json` | Update | vitest tooling, byte-identical to PR #28 (Design §8) |
| `frontend/package-lock.json` | Update | byte-identical to PR #28 (Design §8) |
| `frontend/vitest.config.ts` | New | byte-identical to PR #28 (Design §8) |
| `docs/ROADMAP.md` | Update | FEED-6 status; solo/work tags note |
