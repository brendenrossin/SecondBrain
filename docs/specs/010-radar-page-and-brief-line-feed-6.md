---
id: '010'
title: Radar page and brief line (FEED-6)
project: second-brain
tier: standard
status: Implemented
version: 0.3.1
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
- status: Approved
  date: '2026-11-29'
  note: gate passed
- status: Implemented
  date: '2026-11-29'
  note: gate passed
---
# 010 — Radar page and brief line (FEED-6)

> **v0.3.0 (2026-11-29): round-2 fixes.**
> - **Digest.** Radar is now a digest *segment* only. It never raises the digest's `count`
>   (Brent, 2026-11-29), so it can't trigger or duplicate a push.
> - **Brief line.** It's a status of Radar's latest *complete* run: the maturity stage has
>   finished after this run's fetch, and the run is under 26 hours old.
> - **Health.** It's called once per page load, brief or detail, by the orchestrator, not by each
>   data method.
> - **Never raises.** `radar_summary` catches everything. The client maps every
>   `httpx.RequestError`.
> - **Client lifecycle.** The client is closed after use (a context manager and a `yield`
>   dependency).
> - **Test isolation.** It clears the settings cache and patches `make_client` and the briefing
>   cache.
> - **Bad cursor.** It's renamed (`bad_cursor`), and the page keeps its rows when it happens.
> - **Sightings.** They're paired by index, then the first 10 are kept in Radar's order, with no
>   re-sort.
> - **Detail models.** History and `untrusted` use loose models.
> - **Contract mapping.** It names every schema copy and checks nullability.
> - **Origin.** It's `http` only.
> - **Label.** The page section is "Last 7 days".

> **v0.2.0 (2026-11-29): round-1 fixes.**
> - **Compatibility.** It now rests on the `/v1` path and response validation. `schema_version`
>   is Radar's DB migration level, so the pin is only `>= 1`.
> - **Brief window.** It's anchored on Radar's run bookkeeping.
> - **Loopback origin.** It's now parsed and compared by exact host.
> - **Status mapping.** It's complete and checks status before body. Partial failures have a rule.
> - **Levels.** They include `unknown`.
> - **No Hypothesis.** It's replaced by parametrized tables.
> - **`types.ts`.** It's no longer touched.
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
3. Show "Last 7 days" on the page, from Radar's change events for the last 7 days.
4. Add one line to the morning briefing, e.g. `Radar: 2 new · 1 → established`, describing Radar's
   latest complete daily run, and repeat it as a segment of the push digest without ever making
   the digest notify on its own.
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
- **Radar-driven push notifications.** Radar changes never raise the digest's `count`. A stateless
  window over Radar's run bookkeeping can't promise "exactly once" across late or skipped runs,
  and the weekend review is the main path anyway.
- **Rendering Radar's weekly digest.** The digest is a vault note (`Radar/Digests/YYYY-Www.md`),
  which SecondBrain already indexes. `/v1/digests/*` isn't used.
- **Storing, caching or indexing Radar data in SecondBrain.** No new table, file or store. The
  briefing's existing 60-second in-memory cache is the only reuse.
- **Changing Radar.** No Radar code changes. A real contract-version handshake (separate from
  `schema_version`, which is Radar's DB migration level) would need a Radar spec.
- **A Radar health dashboard.** Health decides the page state, gives a one-line warning when
  Radar's last run had a failed stage, and anchors the brief line. Nothing more.

## Design
```mermaid
flowchart LR
  subgraph RADAR["Radar (separate repo, unchanged)"]
    API["radar api · 127.0.0.1:8730 · GET /v1/*"]
  end
  subgraph SB["SecondBrain backend"]
    CFG["config.py (CHANGED) · radar_enabled=False · radar_origin (loopback http)"] --> CL
    CL["radar/client.py (NEW) · RadarClient (context manager) · sync httpx · Host: 127.0.0.1 · no redirects · status-first mapping"]
    MOD["radar/models.py (NEW) · pydantic mirrors of v1 · Level incl. unknown · RadarResult"]
    CL --> MOD
    DEP["api/dependencies.py (CHANGED) · get_radar_client (yield, closes)"] --> RAPI
    RAPI["api/radar.py (NEW) · GET /api/v1/radar · GET /api/v1/radar/tools/{slug} · health once · _now() seam"] -->|to_thread| CL
    LINE["radar/line.py (NEW) · make_client · radar_summary (catches all) · format_radar_line"] --> CL
    BR["api/briefing.py (CHANGED) · radar_line + radar_changes · digest segment (no count)"] -->|inside existing to_thread| LINE
  end
  CL -->|"GET /v1/health · /v1/tools · /v1/tools/{slug} · /v1/changes"| API
  subgraph UI["Next.js frontend"]
    LIB["lib/radar.ts (NEW) · own fetchJSON · types · BriefingRadarFields"]
    PAGE["app/(dashboard)/radar/page.tsx (NEW) · notice · last 7 days · filters · rows → detail card"]
    RL["components/radar/RadarLine.tsx (NEW) · line prop · on MorningBriefing (CHANGED)"]
    NAV["Sidebar.tsx + MobileNav.tsx (CHANGED) · /radar after Feed"]
  end
  PAGE --> LIB --> RAPI
  RL -->|"briefing.radar_line"| BR
```

**Key decisions**

1. **One sync client, run off the event loop, always closed.**
   - **Where it lives.** `secondbrain/radar/client.py` holds `RadarClient`, a thin wrapper over
     `httpx.Client`. It has `close()`, `__enter__` and `__exit__`.
   - **Off the loop.** The briefing builder is already synchronous and runs in
     `asyncio.to_thread`. The Radar routes call `asyncio.to_thread(<orchestrator>, client, …)`.
   - **Constructor.**
     `RadarClient(origin: str, *, enabled: bool, timeout: httpx.Timeout, transport: httpx.BaseTransport | None = None)`.
     Two factory presets:
     - `RadarClient.for_page(settings, transport=None)`: `httpx.Timeout(3.0, connect=1.0)`;
     - `RadarClient.for_brief(settings, transport=None)`: `httpx.Timeout(1.5)`.

     Both factories also take a keyword-only `enabled: bool | None = None`. It overrides
     `settings.radar_enabled`; the conftest and the test fakes use it.

     These are httpx per-phase timeouts. Against a *hung* Radar, a cold briefing waits about 1.5 s
     per request, and it makes at most two requests. A slow-trickle server could take longer.
     I accept that for one user on loopback.
   - **Requests.** GET only, `follow_redirects=False`, header `Host: 127.0.0.1`.
   - **Origin.** `SECONDBRAIN_RADAR_ORIGIN`, default `http://127.0.0.1:8730`. A field validator
     parses it with `urllib.parse.urlsplit`:
     - The scheme must be `http`; Radar serves plain HTTP on loopback.
     - `hostname` must be exactly `127.0.0.1` or `localhost` (case-insensitive).
     - There must be no userinfo, and `port` must parse.
     - Otherwise the error is `radar_origin must be a loopback http origin, got {value!r}`. A port
       `ValueError` maps to this message too.
     - A non-empty path other than `/`, a query or a fragment gives
       `radar_origin must not have a path, got {value!r}`.

     The stored value is lower-cased, with any trailing `/` removed.
   - **Default off.** `radar_enabled: bool = False`, matching `feed_enabled`: off by default so
     repo cloners aren't affected. Rollout turns it on in `.env`. The client owns the disabled
     check (mapping rule 1). `radar_summary` and the routes never read `radar_enabled`
     themselves.
2. **Test injection, and no live Radar in tests.**
   - **Routes.** They take `client: Annotated[RadarClient, Depends(get_radar_client)]`.
     `get_radar_client` in `api/dependencies.py` is a `yield` dependency:
     `with RadarClient.for_page(get_settings()) as c: yield c`. Tests override it with a client
     on `httpx.MockTransport`.
   - **Briefing.** `radar_summary` calls
     `with secondbrain.radar.line.make_client(settings) as client:`, where `make_client` returns
     `RadarClient.for_brief(settings)`. Tests patch `make_client`, e.g.
     `lambda s: RadarClient.for_brief(s, transport=recording)`. A disabled test therefore uses
     settings with `radar_enabled=False` and asserts that the recording transport got no request.
   - **Conftest.** An autouse fixture in `tests/conftest.py`:
     - sets `SECONDBRAIN_RADAR_ENABLED=false` through `monkeypatch.setenv`;
     - calls `dependencies.get_settings.cache_clear()` before and after each test;
     - patches `secondbrain.radar.line.make_client` to return a disabled client.

     Existing tests, including `tests/test_api_latency.py` with its `MagicMock` settings, then
     never reach 127.0.0.1:8730. Radar tests build `Settings(...)` directly and re-patch what
     they need.
   - **Briefing cache.** Every briefing test resets `secondbrain.api.briefing._cache`, the same
     way `_CLEAR_CACHE` does in `tests/test_briefing_api.py`.
3. **Compatibility is the `/v1` path plus validated shapes.**
   - **The path.** `/v1` pins the major version. A 404 on `/v1/health` means "not a v1 Radar", so
     the state is `incompatible`.
   - **`schema_version`.** It's Radar's SQLite `user_version` (its DB migration level), not a
     contract version. Radar spec 002 will raise it to 2 with additive `/v1` fields. SecondBrain
     requires `schema_version >= RADAR_MIN_SCHEMA_VERSION` (1). A higher value is `ok` and is
     logged once per process at INFO, behind a module flag that tests can reset. A value below 1
     is `incompatible`.
   - **Response models.** Every Radar response is parsed into pydantic models in
     `secondbrain/radar/models.py`, which mirror Radar's `docs/api/v1.schema.json`. They use
     `extra="ignore"`.
     - `Level = Literal["hot", "rising", "established", "faded", "unknown"]` (nullable where Radar
       allows null).
     - `MyCall = Literal["assess", "trial", "adopt", "pass"]`.
     - `Kind = Literal["tool", "harness", "addon", "library", "technique", "talk", "other"]`.
     - `origin` is a plain `str`, so a new Radar origin can't break the page.

     A missing, wrongly typed or wrongly nulled required field, or an unknown Level/MyCall/Kind
     value, is a `ValidationError`, so the state is `incompatible`.
   - **Loose models.** Radar leaves `maturity_history`, `my_call_history` and `untrusted` untyped
     (dicts), so SecondBrain models them loosely:
     - `RadarMaturityEvent` has `at`, `kind`, `from_level` and `to_level`, all optional `str`;
     - `RadarCallEvent` has `at`, `status`, `note` and `actor`, all optional `str`;
     - `untrusted` is `dict[str, list[dict[str, Any]]]`.

     The contract test can't cover these.
   - **Contract test.** `secondbrain/radar/contract.py: check_contract(schema) -> list[str]` maps
     each model to JSON pointers in a committed copy of the schema
     (`tests/fixtures/radar/v1.schema.json`):
     - `RadarHealth` → `/responses/Health`;
     - `RadarStageHealth` → `/responses/Health/$defs/StageHealth`;
     - `RadarToolPage` → `/responses/ToolPage`;
     - `RadarToolSummary` → every `…/$defs/ToolSummary` (ToolPage, Changes);
     - `RadarChanges` → `/responses/Changes`;
     - `RadarChangeItem` → `/responses/Changes/$defs/ChangeItem`;
     - `RadarToolDetail` → `/responses/ToolDetail`;
     - `RadarSighting` → `/responses/ToolDetail/$defs/SightingOut`.

     For each mapping it reports `"<Def>.<field>"` when:
     - a field the model requires isn't required in the schema;
     - the JSON types are incompatible;
     - the schema allows null (`anyOf [T, null]`) where the model doesn't;
     - a Level/MyCall/Kind enum differs from the schema's enum at any location, including both
       `from_level` and `to_level`.

     The top-level `"version"` must be `"v1"`.
4. **Status first, then body. One mapping, in the client, which never raises.** Every client
   method returns `RadarResult[T]` with fields `state`, `data: T | None` and
   `detail: str | None`. The mapping goes top to bottom, and the first match wins:

   | # | Condition | State | `detail` |
   |---|---|---|---|
   | 1 | `enabled` is false (no request is made) | `disabled` | `None` |
   | 2 | any `httpx.RequestError` (connect, read, timeout, protocol, decoding, too many redirects) | `unavailable` | `"{ExceptionClass} at {origin}"` |
   | 3 | status 5xx | `unavailable` | `"HTTP {status} from {path}"` |
   | 4 | status 1xx or 3xx (redirects aren't followed) | `incompatible` | `"HTTP {status} from {path}"` |
   | 5 | status 404 on `/v1/tools/{slug}` | `ok`, with `data=None` (the route turns it into a 404) | `"no radar tool {slug!r}"` |
   | 6 | status 400 on `/v1/tools` when a `cursor` was sent | `bad_cursor` (internal; the route turns it into a 422) | Radar's `error` text |
   | 7 | any other 4xx (including Radar's plain-text TrustedHost 400, a 400 without a cursor, and the 404 on `/v1/health`) | `incompatible` | `"HTTP {status} from {path}"` |
   | 8 | 2xx with an empty body, or a body that isn't valid UTF-8 JSON | `unavailable` | `"non-JSON body from {path}"` |
   | 9 | 2xx JSON that fails the model | `incompatible` | `"{path}: {first error loc} {msg}"` |
   | 10 | health 2xx with `schema_version < 1` | `incompatible` | `"schema_version {n}"` |
   | 11 | otherwise | `ok` | `None` |

   - **Health is checked once, by the orchestrator.** The data methods (`list_tools`, `tool`,
     `changes_since`) don't call `health()`. The three orchestrators each call `health()` exactly
     once and make no other request unless it's `ok`:
     - `radar_page()` and `radar_tool()` in `api/radar.py`;
     - `radar_summary()` in `radar/line.py`.
   - **The page notices** are:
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
     - `state` and `detail`;
     - `health_ok` (Radar's `ok`, false when its last run had a failed stage; null when the state
       isn't `ok`);
     - `tools` and `next_cursor`, from `/v1/tools?limit=50&…filters`;
     - `week: RadarChanges | None`, from `/v1/changes?since=<_now() − 7 days>`, only when there's
       no `cursor`;
     - `week_detail: str | None`.

     The orchestration, in order:
     1. Health. If it isn't `ok`, the response takes that state, with `tools=[]` and `week=null`.
     2. Tools. If they fail, the response takes the failing state, with `tools=[]` and
        `week=null`, and `/v1/changes` isn't called. A `bad_cursor` becomes SecondBrain's 422,
        `invalid cursor; reload the page`.
     3. Changes. If they fail, the state stays `ok` with the tools, `week` is null, and
        `week_detail` holds the failure detail.

     The clock seam is `_now()` in `secondbrain.api.radar`, which returns `datetime.now(UTC)`.
     Every `since` is converted to UTC, truncated to seconds and sent as
     `%Y-%m-%dT%H:%M:%SZ`, which Radar's `parse_since` accepts.
   - **`GET /api/v1/radar/tools/{slug}`** returns `RadarToolResponse` (`state`, `detail`,
     `tool: RadarToolDetail | None`).
     - The slug is checked with `re.fullmatch(r"[^\W_][\w-]{0,199}", slug)`, so a trailing newline
       can't slip through. Anything else is 422, and Radar gets no request.
     - The slug is sent `urllib.parse.quote(slug, safe="")`-encoded.
     - Health is checked first. Any non-`ok` state is 200 with `tool=null`.
     - An unknown slug is HTTP 404 `no radar tool '{slug}'`.
6. **The brief line is a status of Radar's latest complete run, and it never raises.**
   - **What it calls.** `radar_summary(settings, now) -> tuple[str | None, int]` lives in
     `secondbrain/radar/line.py`. `_build_briefing` calls it with `datetime.now(UTC)`. Its whole
     body, including `make_client`, is in `try/except Exception`. On any failure it logs one
     WARNING from `secondbrain.radar.line` and returns `(None, 0)`, the same pattern as
     `_feed_counts`. Steps:
     1. `health()`.
     2. Read `fetch = stages.get("fetch")` and `maturity = stages.get("maturity")`.
        - **Complete run:** both exist with non-null `last_run_at`, and
          `maturity.last_run_at >= fetch.last_run_at`. Radar writes a stage's `runs` row when the
          stage finishes, so this means the latest run got through maturity.
        - **Fresh:** `now - fetch.last_run_at <= 26 h`.
        - **Otherwise** return `(None, 0)`, and make no changes request. That covers an
          incomplete run, a stall, or no run yet.
     3. `changes_since(fetch.last_run_at)`. Events from that run (`new` from notability at
        fetch/resolve, maturity events later) all have `at >= since`.
     4. `format_radar_line(...)`.
   - **Logging.** A `disabled` state logs nothing. Any other non-`ok` state logs one WARNING.
   - **Meaning.** The line says "what Radar's latest run found". Opening the brief again before
     the next run shows the same line on purpose. It's a status line, and it never drives a push.
   - **`format_radar_line(changes) -> tuple[str | None, int]`** is pure. Segments are joined with
     ` · ` after `Radar: `, in this fixed order:
     1. `N new`;
     2. jumps grouped by `to_level` in Level order (hot, rising, established, faded, unknown, with
        null counted as unknown), as `N → <level>`;
     3. `N buzzing`;
     4. `N revived`;
     5. `N faded`.

     `count` is the sum of all five lists. It's `None` when count is 0, and the numbers in the
     line always sum to `count`.
   - **Briefing fields.** `BriefingResponse` gains `radar_line: str | None = None` and
     `radar_changes: int = 0`. The existing 60-second briefing cache covers both.
   - **Digest.** When the digest is already sending (`count > 0` from tasks and feed), its body
     gets an `N on Radar` segment after every feed segment, including `N more`. `radar_changes`
     is **not** added to `count`, so a Radar-only day stays "All clear".
7. **Frontend: separate files, so PR #28 merges cleanly.**
   - **`frontend/src/lib/radar.ts`** holds:
     - the Radar types and fetchers (`/api/v1/radar…` only);
     - its own small `fetchJSON`, with a 30-second timeout, that returns `{status, body}` and
       parses the JSON `detail` from a non-2xx response. It isn't exported from or shared with
       `api.ts`, which PR #28 rewrites;
     - `type BriefingRadarFields = { radar_line?: string | null; radar_changes?: number }`.
       `MorningBriefing` reads `(data as BriefingResponse & BriefingRadarFields).radar_line`, so
       `types.ts` isn't touched.
   - **The page** (`app/(dashboard)/radar/page.tsx`), top to bottom:
     1. the state notice, with the detail text, when the state isn't `ok`, or when the first-page
        call to SecondBrain fails (a rejected fetch or a non-2xx is shown as `unavailable`);
     2. a warning, "Radar's last run had a failed stage", when `health_ok` is false;
     3. "Last 7 days", grouped New / Jumps / Buzz / Revived / Faded (hidden when every list is
        empty; "Last 7 days couldn't be loaded" when `week_detail` is set);
     4. filters: maturity chips (the five levels), my-call chips (four), a kind dropdown, and a
        search box submitted on Enter (no debounce). Filters combine. Changing any filter replaces
        the rows and drops the cursor;
     5. tool rows, with "Load more" only while `next_cursor` is non-null. Load more sends the
        active filters plus `cursor` and appends. If Load more gets a 422, the page keeps the
        existing rows, hides Load more, and shows the response's `detail` with a "Reload" button.
        A follow-up page whose `state` isn't `ok` is handled the same way, showing its `detail`.
        Load more is disabled while a page is in flight. A response for filters that are no
        longer selected is dropped (a generation counter), whether it's a first page or a Load
        more.
   - **Rows** show the name, a kind chip (or "—"), a maturity chip ("unknown" for both null and
     `"unknown"`), a my-call chip (or "—"), stars with the 7-day delta, and last seen.
   - **Clicking a row** toggles a detail card from `/api/v1/radar/tools/{slug}`. It shows:
     - the note and aliases;
     - maturity history (`at`, `from_level → to_level`) and my-call history (`at`, `status`,
       `note`);
     - sightings. Pair `sightings[i]` with `untrusted.sightings[i]` by index first (Radar builds
       both from one query, `seen_at DESC, id DESC`), then take the first 10 in Radar's order,
       with no re-sort. Each shows its date, `source_id`, link, `title` and `snippet` (as text);
     - a footnote, "Set my call with `radar_mark` in a Claude session".

     If the detail call returns 404 or a non-`ok` state, the card shows "Couldn't load details:
     {detail}".
   - **Third-party text is data.**
     - Every Radar string is rendered as a React text node. A non-string `untrusted` value is
       rendered as `JSON.stringify(value)` text.
     - No file under `components/radar/` or `app/(dashboard)/radar/` contains
       `dangerouslySetInnerHTML`, and a static test checks this.
     - An `href` is rendered only for URLs matching `^https?://`, with
       `rel="noopener noreferrer nofollow"` and `target="_blank"`. Anything else is plain text.
   - **`RadarLine.tsx`** takes `line: string | null`. It renders a link to `/radar` with that text,
     or nothing. It's mounted on `MorningBriefing` directly after `<FeedBlock />`.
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
   - The backend needs no new dependency. Hypothesis isn't used, and parametrized tables cover the
     invariants instead (see Properties).

## Acceptance Criteria
```gherkin
Feature: Radar client (secondbrain/radar/client.py), tested with httpx.MockTransport

  Scenario: healthy v1 Radar returns parsed tools
    Given a mock Radar whose /v1/tools returns one tool "orca" with maturity "hot"
    When RadarClient.list_tools() is called
    Then the result state is "ok"
    And the result data has one tool with slug "orca" and maturity "hot"

  Scenario: data methods do not call health
    Given a recording mock Radar
    When list_tools(), tool("orca") and changes_since(since) are called
    Then /v1/health was never requested

  Scenario: a literal "unknown" maturity and an unseen origin parse
    Given a mock Radar whose /v1/tools returns a tool with maturity "unknown" and origin "imported"
    When RadarClient.list_tools() is called
    Then the result state is "ok"

  Scenario: every request uses GET, Host 127.0.0.1 and the filters
    Given a recording mock Radar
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

  Scenario: a broken content encoding is unavailable, not raised
    Given a mock Radar whose /v1/health returns 200 with header Content-Encoding "gzip" and body "not gzip"
    When RadarClient.health() is called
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

  Scenario: a 400 on tools without a cursor is incompatible
    Given a mock Radar whose /v1/tools returns 400 {"error": "bad maturity"}
    When RadarClient.list_tools(maturity="hot") is called
    Then the result state is "incompatible"
    And the result detail contains "HTTP 400"

  Scenario: a 400 on tools with a cursor is a bad cursor
    Given a mock Radar whose /v1/tools returns 400 {"error": "bad cursor 'zz'"} when a cursor is sent
    When RadarClient.list_tools(cursor="zz") is called
    Then the result state is "bad_cursor"
    And the result detail is "bad cursor 'zz'"

  Scenario: a newer schema_version is still compatible and logged once
    Given a mock Radar whose /v1/health returns schema_version 2
    When RadarClient.health() is called twice
    Then both result states are "ok"
    And exactly one INFO record mentions "schema_version 2"

  Scenario: an older schema_version is incompatible
    Given a mock Radar whose /v1/health returns schema_version 0
    When RadarClient.health() is called
    Then the result state is "incompatible"
    And the result detail contains "schema_version 0"

  Scenario: a response missing a required field is incompatible
    Given a mock Radar whose /v1/tools returns a tool without "slug"
    When RadarClient.list_tools() is called
    Then the result state is "incompatible"
    And the result detail contains "slug"

  Scenario: an unknown enum value is incompatible
    Given a mock Radar whose /v1/tools returns a tool with maturity "lukewarm"
    When RadarClient.list_tools() is called
    Then the result state is "incompatible"
    And the result detail contains "maturity"

  Scenario: an additive Radar field is ignored
    Given a mock Radar whose /v1/tools tool carries an extra field "tags"
    When RadarClient.list_tools() is called
    Then the result state is "ok"

  Scenario: disabled Radar makes no network call
    Given a RadarClient built with enabled false on a recording transport
    When list_tools(), tool("orca"), changes_since(since) and health() are called
    Then each result state is "disabled"
    And the transport received no request

  Scenario: timeouts per purpose
    When RadarClient.for_page(settings) and RadarClient.for_brief(settings) are built
    Then the page client's httpx timeout is read 3.0 and connect 1.0
    And the brief client's httpx timeout is 1.5 for connect, read, write and pool

  Scenario: the client closes its connection pool
    When a RadarClient is used in a with block
    Then its httpx.Client is closed after the block

Feature: Radar origin setting (config.py)

  Scenario: the default origin is loopback and Radar is off by default
    Given no SECONDBRAIN_RADAR_* variables
    Then Settings().radar_origin is "http://127.0.0.1:8730"
    And Settings().radar_enabled is false

  Scenario Outline: loopback origins are accepted and normalised
    Given SECONDBRAIN_RADAR_ORIGIN is "<origin>"
    Then Settings().radar_origin is "<stored>"

    Examples:
      | origin                   | stored                  |
      | http://localhost:8730    | http://localhost:8730   |
      | HTTP://LOCALHOST:8730    | http://localhost:8730   |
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
      | https://127.0.0.1:8730          |
      | http://[::1]:8730               |
      | http://:8730                    |
      | http://127.0.0.1:99999          |

  Scenario Outline: an origin with a path, query or fragment is refused
    Given SECONDBRAIN_RADAR_ORIGIN is "<origin>"
    When Settings() is constructed
    Then a pydantic ValidationError is raised whose message contains "radar_origin must not have a path"

    Examples:
      | origin                       |
      | http://127.0.0.1:8730/v1     |
      | http://127.0.0.1:8730?x=1    |
      | http://127.0.0.1:8730#f      |

  Scenario: the test environment never enables Radar
    Given a temporary .env with SECONDBRAIN_RADAR_ENABLED=true
    When Settings() is built under the autouse conftest fixture
    Then radar_enabled is false

Feature: Radar contract (tests/fixtures/radar/v1.schema.json)

  Scenario: SecondBrain's models match the pinned schema
    Given the committed copy of Radar's v1.schema.json
    When check_contract runs
    Then it reports nothing
    And the schema's top-level "version" is "v1"

  Scenario Outline: a removed required field is reported in every copy
    Given a copy of the schema with "slug" removed from <pointer>.required
    When check_contract runs against it
    Then it reports "ToolSummary.slug"

    Examples:
      | pointer                               |
      | /responses/ToolPage/$defs/ToolSummary |
      | /responses/Changes/$defs/ToolSummary  |

  Scenario: a type drift is reported
    Given a copy of the schema with ToolPage's ToolSummary.stars typed "string"
    When check_contract runs against it
    Then it reports "ToolSummary.stars"

  Scenario: a nullability drift is reported
    Given a copy of the schema with ToolPage's ToolSummary.name as anyOf [string, null]
    When check_contract runs against it
    Then it reports "ToolSummary.name"

  Scenario Outline: an enum drift is reported wherever the enum appears
    Given a copy of the schema with "lukewarm" added to the level enum at <field>
    When check_contract runs against it
    Then it reports "<field>"

    Examples:
      | field                  |
      | ToolSummary.maturity   |
      | ChangeItem.to_level    |
      | ChangeItem.from_level  |

Feature: Radar proxy routes (api/radar.py), client injected via get_radar_client

  Scenario: the page payload on a healthy Radar
    Given a healthy mock Radar with 2 tools and 1 "new" change in the last 7 days
    When GET /api/v1/radar is requested
    Then the response is 200 with state "ok", 2 tools and health_ok true
    And week.new has 1 tool and week_detail is null
    And /v1/health was requested exactly once

  Scenario: the week window is the last 7 days
    Given _now() returns 2026-11-29T12:00:00.123456+00:00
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
      | query                   |
      | maturity=lukewarm       |
      | status=maybe            |
      | kind=gadget             |
      | q=<101 characters>      |
      | cursor=<501 characters> |

  Scenario: a 100-character search is accepted
    When GET /api/v1/radar with q of exactly 100 characters is requested
    Then the response is 200

  Scenario: disabled Radar
    Given a client built with enabled false
    When GET /api/v1/radar is requested
    Then the response is 200 with state "disabled", tools [] and week null
    And the transport received no request

  Scenario Outline: a non-ok health stops the page before any data call
    Given a mock Radar whose /v1/health <health>
    When GET /api/v1/radar is requested
    Then the response is 200 with state "<state>", tools [] and week null
    And the detail contains "<detail>"
    And Radar did not receive /v1/tools or /v1/changes

    Examples:
      | health                         | state        | detail       |
      | raises httpx.ConnectError      | unavailable  | ConnectError |
      | returns 503                    | unavailable  | HTTP 503     |
      | returns 404                    | incompatible | HTTP 404     |
      | returns schema_version 0       | incompatible | schema_version 0 |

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
    And Radar received /v1/tools

  Scenario: a bad cursor is SecondBrain's 422
    Given a healthy mock Radar whose /v1/tools returns 400 when cursor "zz" is sent
    When GET /api/v1/radar?cursor=zz is requested
    Then the response is 422 with detail "invalid cursor; reload the page"

  Scenario: tool detail
    Given a healthy mock Radar with tool "orca"
    When GET /api/v1/radar/tools/orca is requested
    Then the response is 200 with state "ok" and tool.slug "orca"
    And /v1/health was requested exactly once

  Scenario: tool detail for an unknown slug
    Given a healthy mock Radar whose /v1/tools/nope returns 404 {"error": "no tool 'nope'"}
    When GET /api/v1/radar/tools/nope is requested
    Then the response is 404 with detail "no radar tool 'nope'"

  Scenario: tool detail when Radar is down
    Given a mock transport that raises httpx.ConnectError
    When GET /api/v1/radar/tools/orca is requested
    Then the response is 200 with state "unavailable" and tool null
    And Radar did not receive /v1/tools/orca

  Scenario: tool detail with an invalid body
    Given a healthy mock Radar whose /v1/tools/orca body lacks "slug"
    When GET /api/v1/radar/tools/orca is requested
    Then the response is 200 with state "incompatible" and tool null

  Scenario Outline: bad slugs never reach Radar
    When GET /api/v1/radar/tools/<raw path segment> is requested
    Then the response is <status>
    And Radar received no request

    Examples:
      | raw path segment | status |
      | %2E%2E           | 422    |
      | .hidden          | 422    |
      | _x               | 422    |
      | orca%0A          | 422    |
      | <201 × "a">      | 422    |
      | a%2Fb            | 404    |

  Scenario Outline: boundary slugs are forwarded
    When GET /api/v1/radar/tools/<slug> is requested
    Then Radar received a request for raw path "/v1/tools/<sent>"

    Examples:
      | slug        | sent          |
      | <200 × "a"> | <200 × "a">   |
      | a_b         | a_b           |
      | café        | caf%C3%A9     |

  Scenario Outline: the routes run the client off the event loop
    Given secondbrain.api.radar.asyncio.to_thread is patched with a recording wrapper
    When GET <route> is requested
    Then to_thread was called with the route's orchestrator and the injected RadarClient

    Examples:
      | route                     |
      | /api/v1/radar             |
      | /api/v1/radar/tools/orca  |

Feature: Radar line in the briefing and digest

  Scenario: the line describes the latest complete run
    Given now is 2026-11-29T16:00:00Z
    And health stages fetch.last_run_at "2026-11-29T14:30:00Z" and maturity.last_run_at "2026-11-29T14:36:00Z"
    And /v1/changes returns 2 new, 1 jump to "established" and 1 faded
    When radar_summary(settings, now) is called
    Then it returns ("Radar: 2 new · 1 → established · 1 faded", 4)
    And Radar received /v1/changes with since "2026-11-29T14:30:00Z"
    And /v1/health was requested exactly once

  Scenario: an earlier run's events are outside the window
    Given a mock /v1/changes that filters its events by the since it receives
    And one "new" event at 2026-11-28T15:00:00Z and one at 2026-11-29T15:00:00Z
    And the latest complete run's fetch.last_run_at is "2026-11-29T14:30:00Z"
    When radar_summary(settings, 2026-11-29T16:00:00Z) is called
    Then it returns ("Radar: 1 new", 1)

  Scenario: a run in progress shows no line
    Given fetch.last_run_at "2026-11-30T14:30:00Z" and maturity.last_run_at "2026-11-29T14:36:00Z"
    When radar_summary(settings, 2026-11-30T14:40:00Z) is called
    Then it returns (None, 0)
    And /v1/changes was not requested

  Scenario Outline: the 26-hour freshness boundary
    Given a complete run with fetch.last_run_at "2026-11-29T14:30:00Z"
    When radar_summary(settings, <now>) is called
    Then the result is <result>

    Examples:
      | now                   | result                          |
      | 2026-11-30T16:29:00Z  | a line, with /v1/changes requested |
      | 2026-11-30T16:31:00Z  | (None, 0), with no /v1/changes request |

  Scenario Outline: missing stage data shows no line
    Given health stages <stages>
    When radar_summary(settings, now) is called
    Then it returns (None, 0)
    And /v1/changes was not requested

    Examples:
      | stages                                   |
      | {}                                       |
      | fetch with last_run_at null              |
      | fetch present, maturity missing          |

  Scenario: since is normalised to whole UTC seconds
    Given a complete run with fetch.last_run_at "2026-11-29T14:30:00.5+00:00"
    When radar_summary(settings, now) is called
    Then Radar received /v1/changes with since "2026-11-29T14:30:00Z"

  Scenario: changes failing after a good health shows no line
    Given a complete recent run and /v1/changes returning 503
    When radar_summary(settings, now) is called
    Then it returns (None, 0)
    And exactly one WARNING record comes from "secondbrain.radar.line"

  Scenario: a failed stage still produces a line
    Given health ok false with a complete recent run and 1 new change
    When radar_summary(settings, now) is called
    Then it returns ("Radar: 1 new", 1)

  Scenario: disabled Radar logs nothing
    Given settings with radar_enabled false
    When radar_summary(settings, now) is called
    Then it returns (None, 0)
    And no log record comes from "secondbrain.radar.line"

  Scenario Outline: internal errors never reach the briefing
    Given <fault>
    When GET /api/v1/briefing is requested
    Then the response is 200 with radar_line null and radar_changes 0
    And exactly one WARNING record comes from "secondbrain.radar.line"

    Examples:
      | fault                                                                 |
      | radar.line.make_client is patched to raise RuntimeError("boom")        |
      | health returns fetch.last_run_at "2026-11-29T14:30:00" with no offset |
      | radar.line.format_radar_line is patched to raise ValueError            |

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
    Given the briefing cache is reset
    And radar.line.make_client returns RadarClient.for_brief(enabled settings, transport=a healthy mock with 2 new changes in the latest complete run)
    When GET /api/v1/briefing is requested
    Then radar_line is "Radar: 2 new" and radar_changes is 2

  Scenario: the briefing cache covers Radar
    Given the briefing cache is reset and make_client uses a recording healthy mock
    When GET /api/v1/briefing is requested twice within 60 seconds
    Then the recording transport saw one /v1/health and one /v1/changes

  Scenario: Radar down leaves the briefing intact
    Given the fixture vault, the briefing cache reset before each build, and make_client using a ConnectError transport
    When GET /api/v1/briefing is requested
    Then the response is 200
    And radar_line is null and radar_changes is 0
    And every non-radar field equals the briefing built with a disabled client
    And no exception is raised

  Scenario: Radar disabled makes no call from the briefing
    Given the briefing cache is reset
    And make_client returns RadarClient.for_brief(settings with radar_enabled false, transport=recording)
    When GET /api/v1/briefing is requested
    Then radar_line is null
    And the recording transport received no request

  Scenario: the latency test's mocked settings stay safe
    Given tests/test_api_latency.py's MagicMock settings override
    When its briefing request runs under the autouse fixture
    Then it passes and no request reaches 127.0.0.1:8730

  Scenario: the digest adds Radar after the feed segments without counting it
    Given a briefing with 1 overdue task, feed_counts {"ai": 2, "general": 1} and radar_changes 3
    When the digest is built
    Then the body is "1 overdue · 2 AI updates · 1 more · 3 on Radar"
    And count is 4

  Scenario: Radar alone never makes the digest notify
    Given a briefing with no tasks, no feed items and radar_changes 3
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

  Scenario: "Last 7 days" groups the week's changes
    Given week has 1 new tool "Herder" and 1 jump of "Orca" to "established"
    When the Radar page renders
    Then a "Last 7 days" section shows "Herder" under New and "Orca → established" under Jumps

  Scenario: an empty week hides the section
    Given week has every list empty
    When the Radar page renders
    Then no "Last 7 days" heading is present

  Scenario: a failed week shows a short notice and the tools
    Given state "ok", 1 tool, week null and week_detail "non-JSON body from /v1/changes"
    When the Radar page renders
    Then "Last 7 days couldn't be loaded" is shown and the tool row is shown

  Scenario Outline: each filter control refetches with its parameter
    When the user <action>
    Then fetch is called with a URL containing "<param>" and no "cursor"

    Examples:
      | action                                  | param           |
      | clicks the "rising" maturity chip        | maturity=rising |
      | clicks the "trial" my-call chip          | status=trial    |
      | selects "harness" in the kind dropdown   | kind=harness    |
      | types "mcp" in search and presses Enter  | q=mcp           |

  Scenario: filters combine
    When the user clicks the "rising" maturity chip and then the "trial" my-call chip
    Then the last fetch URL contains "maturity=rising" and "status=trial"

  Scenario: Load more keeps the filters and appends
    Given the "hot" maturity chip is selected and the response has 1 tool and next_cursor "c1"
    When the user clicks "Load more"
    Then fetch is called with a URL containing "maturity=hot" and "cursor=c1"
    And the second page's tools appear below the first

  Scenario: changing a filter after Load more replaces the rows
    Given two pages are loaded
    When the user clicks the "established" maturity chip
    Then only the new response's rows are shown

  Scenario: no Load more without a cursor
    Given the response has next_cursor null
    When the Radar page renders
    Then there is no "Load more" button

  Scenario: a bad cursor keeps the rows and offers a reload
    Given the first page has 1 tool and next_cursor "c1"
    And the Load more fetch returns 422 {"detail": "invalid cursor; reload the page"}
    When the user clicks "Load more"
    Then the first tool row is still shown
    And "invalid cursor; reload the page" and a "Reload" button are shown
    And there is no "Load more" button

  Scenario: a row expands into the detail card
    Given /api/v1/radar/tools/orca returns a tool with note "agent orchestrator", alias "orca-ai", maturity history [{at "2026-11-20", from_level "unknown", to_level "hot"}], my-call history [{at "2026-11-21", status "trial", note "try in witt"}] and 1 sighting with source "hn" whose untrusted title is "Show HN: Orca" and snippet "an orchestrator"
    When the user clicks the "Orca" row
    Then the card shows "agent orchestrator", "orca-ai", "unknown → hot", "trial", "try in witt", "hn", "Show HN: Orca" and "an orchestrator"
    And the card says "radar_mark"

  Scenario: sightings keep Radar's order and their own titles
    Given a tool detail with 12 sightings in Radar's order, several sharing the same seen_at date, each with a distinct source_id and a distinct untrusted title
    When the detail card renders
    Then exactly the first 10 sightings are shown, in Radar's order
    And each shown title is in the same item as its own source_id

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

  Scenario Outline: SecondBrain failing on the first page shows the unavailable notice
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
    Given a tool whose name, note, an alias, an untrusted sighting title and an untrusted snippet each contain "<img src=x onerror=alert(1)>"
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

  Scenario: MorningBriefing mounts the line after the feed block
    Given /api/v1/briefing returns a briefing with radar_line "Radar: 2 new"
    When MorningBriefing renders
    Then a link to "/radar" with text "Radar: 2 new" is shown
    And it comes after the feed block in document order

  Scenario: Sidebar links to /radar after Feed
    When Sidebar renders
    Then a link to "/radar" labelled "Radar" directly follows the "Feed" link

  Scenario: MobileNav links to /radar after Feed under More
    When MobileNav renders and the user opens "More"
    Then a link to "/radar" labelled "Radar" directly follows the "Feed" link
    And "/radar" is not among the primary tabs
```

## Properties
_Covered by exhaustive parametrized tables instead of Hypothesis. Hypothesis isn't on `main`; PR #28
adds it, and this branch doesn't couple to that. The input spaces are small and finite:_
- **The line's numbers sum to its count, and it's None exactly when the count is 0.** Checked
  over every combination of 0–2 items in each of the five lists, with jumps' `to_level` drawn
  from all five levels plus null: `tests/test_radar_line.py::test_line_counts_sum_to_total`.
- **The client maps every status and body exactly per the table, and never raises.** The matrix
  covers statuses {100, 101, 200, 204, 301, 302, 304, 400, 403, 404, 409, 422, 429, 500, 502,
  503, 504, 599}, crossed with bodies {valid model JSON, `{}`, `[]`, `"not json"`, empty, invalid
  UTF-8}, for each of the four methods.
  - Each cell asserts the exact state its rule gives. For example: 101 → incompatible; 204 +
    empty → unavailable; 429 → incompatible; 599 → unavailable; 200 + invalid UTF-8 →
    unavailable; 200 + `{}` → incompatible.
  - Each of `ConnectError`, `ReadTimeout`, `RemoteProtocolError`, `ReadError`, `DecodingError`
    and `TooManyRedirects` asserts `unavailable`.
  - Tests: `tests/test_radar_client.py::test_client_status_body_matrix_maps_per_table` and
    `::test_client_request_errors_are_unavailable`.
- _No state machine:_ the client is stateless request/response, with no retries or sequences.

## Risks & Open Questions
- **PR #28 merge order.** PR #28 rewrites `api.ts`, `types.ts`, `FeedBlock.tsx`, `models.py` and
  `api/feed.py`, and adds vitest and Hypothesis.
  - From that list, this spec touches only `models.py` (two fields appended to
    `BriefingResponse`, away from PR #28's additions), plus the vitest files, taken
    byte-identical (Design §8).
  - `MorningBriefing.tsx`, `Sidebar.tsx`, `MobileNav.tsx`, `conftest.py` and `dependencies.py`
    aren't in PR #28 (checked with `git diff --stat` on 2026-11-29). If PR #28 changes its vitest
    files again before merging, re-sync them, or rebase once it lands.
- **Spec number.** PR #28 holds spec 009 and `main` doesn't yet, so this spec is 010 to avoid a
  collision.
- **The brief line leans on undocumented Radar facts.**
  - A stage's `runs` row is written when the stage finishes.
  - Maturity runs after fetch in `radar daily`.
  - `sightings` and `untrusted.sightings` are built from one query, so they pair by index.

  None of these is in Radar's v1 schema. If Radar changes any of them, the line may be missing for
  a day or titles may mismatch. Neither corrupts anything, and the page still works. Worth
  stating in Radar's README if a Radar spec touches them.
- **Manual and MCP runs.** A `radar fetch` run by hand moves the fetch anchor without a maturity
  run after it, so the line hides until the next daily run. `radar_add`/`radar_alias` `new`
  events between runs show only in "Last 7 days". Both are acceptable.
- **Radar is young.** It was installed 2026-11-29, and its first `radar daily` run was in
  progress while this spec was drafted.
  - There are 334 notable tools, so the list must stay notable-only (Radar's default) and paged.
  - Every maturity is null until the maturity stage has run twice, so the first days show
    "unknown" everywhere. That's real, not a bug.
  - Radar's 8-weekend keep-or-cut check could stop the service. Then this page reads
    `unavailable` until FEED-6 is removed. Brent chose the full page anyway (2026-11-29).
- **Schema drift goes unnoticed until the fixture is refreshed.** The contract test checks the
  models against the committed copy. Runtime validation catches real drift as `incompatible`, so
  nothing silently breaks. Refreshing the fixture is a manual step whenever Radar's schema
  changes.
- **One bad tool row hides the whole list.** Validation is all-or-nothing per response. I chose
  this on purpose: a contract break should be loud, not partial.
- **Latency.** Against a hung Radar, a cold briefing waits about 3 s, once per 60-second cache
  window. A slow-trickle server could take longer, because httpx timeouts are per phase. That's
  acceptable for one user on loopback.

### Deferred from code review
Code review, 2026-11-29: Low findings, not fixed in this spec.
- The brief line treats a run whose maturity stage *failed* as complete, so it may miss
  jumps and fades. A `last_status == "ok"` check needs a spec decision.
- A fetch `last_run_at` in the future (clock skew) passes the 26-hour freshness check.
- `check_contract` treats a schema property with no `type` as compatible. It would report an
  enum moved behind a `$ref` with a misleading reason.
- "Last 7 days" renders `name → level` for buzz, revived and faded too. For buzz, a null
  `to_level` would read "→ unknown".
- `GET /api/v1/radar?q=` forwards an empty `q` to Radar. The UI never sends one.
- `json.loads` auto-detects UTF-16/32 bodies, so rule 8 is "valid JSON", not strictly UTF-8.
- `get_radar_client` builds and closes an `httpx.Client` even when Radar is disabled. The cost
  is negligible.
- Filters stay clickable under a non-ok notice, and each click refetches.
- `radar_page` passes `tools.state` without the `cast` used elsewhere. It's safe, because
  `bad_cursor` is handled first.
- (Re-review.) The Load more double-submit guard reads `loadingMore` from React state, not a
  ref. It holds today because the button is disabled once it re-renders.
- (Re-review.) No test covers a filter change while a Load more is in flight, and the slow-response
  test settles with a bare `setTimeout(0)` outside `act`.
- (Re-review.) While a new first page loads, the chips show the new filters but the rows are still
  the old ones.

## Files
| File | Action | Note |
|---|---|---|
| `src/secondbrain/radar/__init__.py` | New | package marker |
| `src/secondbrain/radar/models.py` | New | v1 mirrors (`RadarHealth`, `RadarStageHealth`, `RadarToolSummary`, `RadarToolDetail`, `RadarSighting`, `RadarMaturityEvent`, `RadarCallEvent`, `RadarChangeItem`, `RadarChanges`, `RadarToolPage`), `Level`/`MyCall`/`Kind`, `RADAR_MIN_SCHEMA_VERSION`, `RadarState`, `RadarResult`, `RadarPageResponse`, `RadarToolResponse` |
| `src/secondbrain/radar/client.py` | New | `RadarClient` (`health`, `list_tools`, `tool`, `changes_since`, context manager), `for_page`/`for_brief`, status-first mapping |
| `src/secondbrain/radar/contract.py` | New | `check_contract(schema) -> list[str]` |
| `src/secondbrain/radar/line.py` | New | `make_client`, `radar_summary`, `format_radar_line` |
| `src/secondbrain/api/radar.py` | New | routes, `radar_page`/`radar_tool` orchestrators, `_now()` |
| `src/secondbrain/api/dependencies.py` | Update | `get_radar_client` (yield, closes) |
| `src/secondbrain/api/briefing.py` | Update | `radar_line`, `radar_changes`; digest segment without count |
| `src/secondbrain/models.py` | Update | `BriefingResponse.radar_line`, `BriefingResponse.radar_changes` |
| `src/secondbrain/config.py` | Update | `radar_enabled=False`, `radar_origin` + validator |
| `src/secondbrain/main.py` | Update | include the Radar router |
| `.env.example` | Update | `SECONDBRAIN_RADAR_ENABLED`, `SECONDBRAIN_RADAR_ORIGIN` |
| `tests/conftest.py` | Update | autouse fixture: Radar off, settings cache cleared, `make_client` disabled |
| `tests/fixtures/radar/v1.schema.json` | New | committed copy of Radar's `docs/api/v1.schema.json` |
| `tests/radar_fakes.py` | New | recording fake Radar on `httpx.MockTransport` + v1 payload builders |
| `tests/test_radar_client.py` | New | client scenarios + status/body matrix |
| `tests/test_radar_config.py` | New | origin setting scenarios |
| `tests/test_radar_contract.py` | New | contract scenarios |
| `tests/test_radar_api.py` | New | proxy route scenarios |
| `tests/test_radar_line.py` | New | line, window, briefing, digest and latency-regression scenarios + sum table |
| `frontend/src/lib/radar.ts` | New | Radar types, own `fetchJSON`, fetchers, `BriefingRadarFields` |
| `frontend/src/app/(dashboard)/radar/page.tsx` | New | the Radar page |
| `frontend/src/components/radar/RadarTools.tsx` | New | filters, rows, Load more, detail card |
| `frontend/src/components/radar/RadarWeek.tsx` | New | "Last 7 days" section |
| `frontend/src/components/radar/RadarStateNotice.tsx` | New | non-ok state notice |
| `frontend/src/components/radar/RadarLine.tsx` | New | brief line link |
| `frontend/src/components/radar/Radar.test.tsx` | New | page, week, filters, card, notice and safety scenarios |
| `frontend/src/components/radar/RadarLine.test.tsx` | New | RadarLine + MorningBriefing mount scenarios |
| `frontend/src/components/layout/Nav.test.tsx` | New | both navs link to /radar after Feed |
| `frontend/src/components/briefing/MorningBriefing.tsx` | Update | render `RadarLine` after `FeedBlock` |
| `frontend/src/components/layout/Sidebar.tsx` | Update | `/radar` entry + `NAV_COLORS` |
| `frontend/src/components/layout/MobileNav.tsx` | Update | `/radar` entry in `moreItems` |
| `frontend/package.json` | Update | vitest tooling, byte-identical to PR #28 (Design §8) |
| `frontend/package-lock.json` | Update | byte-identical to PR #28 (Design §8) |
| `frontend/vitest.config.ts` | New | byte-identical to PR #28 (Design §8) |
| `docs/ROADMAP.md` | Update | FEED-6 status; solo/work tags note |

Build base: 7668f6236ddbd39424f9b4172ce9cfd56204c68b

Rebased build base (the same plan commit after rebasing onto main at 7703980, 2026-11-30): d923fd2397ede3fa0cb9bb612c4c79e9d594ea1e. Code review ranges use this one.

## Implementation Plan
> **Status:** Approved — ready to execute.
>
> **Executor notes:**
> - Work only in `~/code/second-brain-feed6` (branch `feat/feed-6-radar`). Never touch
>   `~/code/second-brain`, and don't restart SecondBrain's launchd services.
> - Tests use `tmp_path` and `httpx.MockTransport` only; never the live Radar, db or vault.
> - Always run `uv run python -m pytest`.
> - Stage files by name.
> - Frontend checks: `cd frontend && npx vitest run`, `npm run lint` and `npm run build`. Never
>   put CSS outside `@layer` in `globals.css`.
> - Run code-simplifier before each phase commit.

### Phase 1 — Settings and test isolation
- [x] 1.1 Add `radar_enabled=False`, `radar_origin` and the loopback validator to `config.py`;
  add both variables to `.env.example`. Tests: every origin scenario in `tests/test_radar_config.py`.
  — files: `src/secondbrain/config.py`, `.env.example`, `tests/test_radar_config.py`
  — done when: `uv run python -m pytest tests/test_radar_config.py -q` passes.
- [x] 1.2 Add the autouse conftest fixture (setenv false, `get_settings.cache_clear()` before and
  after, `make_client` patched to a disabled client; the patch target is created in 2.4, so guard
  it with `raising=False` until then). Add "the test environment never enables Radar".
  — files: `tests/conftest.py`, `tests/test_radar_config.py`
  — done when: the full suite (`uv run python -m pytest -q`) is green, with the same pass count
  as main plus the new tests.

### Phase 2 — Radar models, client and contract
- [x] 2.1 Copy Radar's `docs/api/v1.schema.json` to `tests/fixtures/radar/`. Add `radar/models.py`
  with the v1 mirrors, loose history and untrusted models, `RadarState`, `RadarResult`, and the
  response models.
  — files: `src/secondbrain/radar/__init__.py`, `src/secondbrain/radar/models.py`,
  `tests/fixtures/radar/v1.schema.json`
  — done when: `uv run python -c "import secondbrain.radar.models"` succeeds and ruff is clean.
- [x] 2.2 Add `radar/contract.py: check_contract` plus every contract scenario.
  — files: `src/secondbrain/radar/contract.py`, `tests/test_radar_contract.py`
  — done when: `uv run python -m pytest tests/test_radar_contract.py -q` passes, and the drift
  cases fail when the check is stubbed to `return []`.
- [x] 2.3 Add `radar/client.py`: `RadarClient`, the status-first mapping, `for_page`/`for_brief`
  and the context manager. Write the client scenarios first, plus the status/body matrix and the
  request-error table.
  — files: `src/secondbrain/radar/client.py`, `tests/test_radar_client.py`
  — done when: `uv run python -m pytest tests/test_radar_client.py -q` passes.

### Phase 3 — Brief line, briefing and digest
- [x] 3.1 Add `radar/line.py`: `format_radar_line` with the sum table and segment scenarios, then
  `make_client` and `radar_summary` with the complete-run, freshness, missing-stage, since,
  logging and never-raises scenarios.
  — files: `src/secondbrain/radar/line.py`, `tests/test_radar_line.py`
  — done when: `uv run python -m pytest tests/test_radar_line.py -q` passes.
- [x] 3.2 Wire it in:
  - `BriefingResponse.radar_line` and `radar_changes`;
  - `_build_briefing` calls `radar_summary`;
  - `_build_digest` adds the segment without changing count.

  Add the briefing, cache, digest and latency-regression scenarios.
  — files: `src/secondbrain/models.py`, `src/secondbrain/api/briefing.py`, `tests/test_radar_line.py`
  — done when: `uv run python -m pytest tests/test_radar_line.py tests/test_briefing_api.py tests/test_digest_api.py tests/test_briefing.py tests/test_digest.py tests/test_api_latency.py -q`
  passes.

### Phase 4 — Proxy routes
- [x] 4.1 Add the `get_radar_client` yield dependency, and `api/radar.py` with the
  `radar_page`/`radar_tool` orchestrators, both routes, `_now()` and the slug check. Register the
  router in `main.py`. Add every route scenario.
  — files: `src/secondbrain/api/dependencies.py`, `src/secondbrain/api/radar.py`,
  `src/secondbrain/main.py`, `tests/test_radar_api.py`
  — done when: `uv run python -m pytest tests/test_radar_api.py -q` passes.
- [x] 4.2 Run the backend phase gate: `uv run ruff check .`, `uv run mypy src`, then the full
  `uv run python -m pytest -q`. Simplify, then commit phases 1–4.
  — done when: all three are clean and green, with the summary pasted.

### Phase 5 — Frontend
- [x] 5.1 Bring in vitest. (PR #28 merged 2026-11-30, so this took the rebase path: the three files equal `origin/main`; `npx vitest run` gives 30 passed.) Rebase if PR #28 has merged; otherwise check out PR #28's
  `frontend/package.json`, `package-lock.json` and `vitest.config.ts` byte-identical, then run
  `npm ci`.
  — files: `frontend/package.json`, `frontend/package-lock.json`, `frontend/vitest.config.ts`
  — done when: `git diff origin/feat/006-feed-2-slice-1 -- frontend/package.json frontend/package-lock.json frontend/vitest.config.ts`
  is empty, and `npx vitest run` exits 0.
- [x] 5.2 Add `lib/radar.ts` (types, own `fetchJSON`, fetchers, `BriefingRadarFields`) and
  `RadarLine.tsx`, then mount it in `MorningBriefing.tsx`. Tests: the RadarLine and mount
  scenarios.
  — files: `frontend/src/lib/radar.ts`, `frontend/src/components/radar/RadarLine.tsx`,
  `frontend/src/components/radar/RadarLine.test.tsx`,
  `frontend/src/components/briefing/MorningBriefing.tsx`
  — done when: `npx vitest run src/components/radar/RadarLine.test.tsx` passes.
- [x] 5.3 Build the page, `RadarStateNotice`, `RadarWeek` and `RadarTools` (filters, Load more,
  bad-cursor handling, detail card), and the `/radar` route. Tests: every page scenario,
  including the safety and static checks.
  — files: `frontend/src/app/(dashboard)/radar/page.tsx`, `frontend/src/components/radar/*.tsx`,
  `frontend/src/components/radar/Radar.test.tsx`
  — done when: `npx vitest run src/components/radar` passes.
- [x] 5.4 Add the nav entries to Sidebar and MobileNav, plus the nav tests.
  — files: `frontend/src/components/layout/Sidebar.tsx`,
  `frontend/src/components/layout/MobileNav.tsx`,
  `frontend/src/components/layout/Nav.test.tsx`
  — done when: `npx vitest run src/components/layout` passes.
- [x] 5.5 Run the frontend phase gate: `npx vitest run`, `npm run lint` and `npm run build`.
  Simplify, then commit phase 5.
  — done when: all three exit 0, with the output pasted.

### Phase 6 — Docs
- [x] 6.1 Update the ROADMAP FEED-6 row (In progress → PR, with the solo/work tags note) and the
  CLAUDE.md env var list.
  — files: `docs/ROADMAP.md`, `CLAUDE.md`
  — done when: `git diff --stat` shows both, and the row cites spec 010 and ADR-015.

### Verification
- [x] ruff clean (`uv run ruff check .`)
- [x] mypy clean (`uv run mypy src`)
- [x] pytest green (`uv run python -m pytest -q`; paste the summary line)
- [x] vitest, lint and build green
- [x] Import smoke test: `uv run python -c "import secondbrain.radar.client, secondbrain.radar.line, secondbrain.radar.contract, secondbrain.api.radar"`
- [x] Live read-only smoke test against the running Radar, outside pytest. Build
  `RadarClient.for_page(Settings(radar_enabled=True))`, call `health()` and `list_tools()`, and
  run `radar_summary` once. Record the states and the line (no writes).
  Result 2026-11-29: health ok (schema 1); list_tools ok, 50 tools plus a next_cursor; tool ok;
  changes over 7 days ok (17 new); `radar_summary` gave `(None, 0)`, because Radar's first daily run
  was still enriching and maturity hadn't run yet. That's the incomplete-run rule working.

### Key decisions
| Decision | Rationale |
|---|---|
| Compatibility = `/v1` path + validation; `schema_version >= 1` | `schema_version` is Radar's DB migration level (ADR-015) |
| Radar is a digest segment, never `count` | No stateless "exactly once" exists; Brent chose it (ADR-015) |
| Brief line = latest complete run, under 26 h | Avoids partial counts mid-run; a status, not a notification |
| Health called once per orchestrator | One request, no race between checks |
| Separate `lib/radar.ts`, vitest byte-identical to PR #28 | Clean merge with PR #28 |
| Parametrized tables instead of Hypothesis | No dependency coupling to PR #28 |
| Radar off by default, conftest forces it off | Cloners and the test suite never reach a live Radar |
