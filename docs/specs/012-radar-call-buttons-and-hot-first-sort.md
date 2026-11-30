---
id: '012'
title: Radar call buttons and hot-first sort
project: second-brain
tier: quick
status: Implemented
version: 0.1.0
created: '2026-11-29'
updated: '2026-11-29'
tags: []
history:
- status: Draft
  date: '2026-11-29'
  note: created
- status: Approved
  date: '2026-11-29'
  note: gate passed
- status: Implemented
  date: '2026-11-29'
  note: gate passed
---
# 012 — Radar call buttons and hot-first sort

## Intent
Radar spec 004 adds two things to Radar's local API:
- `GET /v1/tools?sort=signal`, which lists hot, then rising, then established, then by stars;
- `POST /v1/tools/{slug}/call`, which sets my call. It refuses any browser-shaped request, so
  SecondBrain must call it server-side.

This spec uses both in SecondBrain, so Brent can act on the Radar page:
- the list is hot-first by default, with a sort dropdown ("Hot first / Recently added");
- the decision panel's "Your call" gets Assess / Trial / Adopt / Pass buttons that set the call,
  highlight it, and update the row.

Proxy rules:
- SecondBrain's proxy route is `POST /api/v1/radar/tools/{slug}/call`.
- It's guarded by the existing `reject_cross_site` (ADR-016), because it changes state.
- It calls Radar with httpx server-side, so no `Origin` or `Sec-Fetch-*` header is forwarded.
- Calls from the page count as Radar usage (Radar ADR-009, spec 004).

Rows can be repeated across pages when Radar's daily run moves a tool between page requests
(Radar 004 Design §1), so the page dedupes rows by slug.

## Acceptance Criteria
```gherkin
Feature: Radar call buttons and hot-first sort (backend pytest with MockTransport; frontend vitest)

  Scenario: the page asks Radar for hot-first by default
    When GET /api/v1/radar is requested with no sort
    Then Radar received /v1/tools with sort=signal

  Scenario: the recent sort is forwarded, and a bad sort never reaches Radar
    When GET /api/v1/radar?sort=recent is requested
    Then Radar received sort=recent
    And GET /api/v1/radar?sort=stars is a 422 with no request to Radar

  Scenario: setting a call goes through Radar server-side
    Given a healthy Radar whose POST /v1/tools/orca/call returns orca's summary with my_call "trial"
    When POST /api/v1/radar/tools/orca/call is sent with {"status": "trial", "note": ""}
    Then the response is 200 with state "ok" and tool.my_call "trial"
    And Radar received a POST with JSON {"status": "trial", "note": ""}, Content-Type application/json, and no Origin or Sec-Fetch-Site header

  Scenario: a cross-site browser request is refused before Radar
    When POST /api/v1/radar/tools/orca/call is sent with Sec-Fetch-Site "cross-site"
    Then the response is 403 and Radar received no request

  Scenario Outline: a bad request never reaches Radar
    When POST /api/v1/radar/tools/<slug>/call is sent with <body>
    Then the response is 422 and Radar received no request

    Examples:
      | slug  | body                                |
      | orca  | {"status": "maybe"}                 |
      | orca  | {"status": "trial", "note": <501 chars>} |
      | .bad  | {"status": "trial"}                 |

  Scenario: an unknown tool is a 404
    Given Radar's POST /v1/tools/nope/call returns 404
    When POST /api/v1/radar/tools/nope/call is sent with {"status": "trial"}
    Then the response is 404 with detail "no radar tool 'nope'"

  Scenario: Radar down or refusing gives a state, not a 5xx
    Given Radar raises ConnectError, or its call route returns 403
    When POST /api/v1/radar/tools/orca/call is sent with {"status": "trial"}
    Then the response is 200 with state "unavailable" or "incompatible" and tool null

  Scenario: the panel's call buttons set the call and update the row
    Given the panel shows orca with my_call null
    When the user clicks "Trial"
    Then the page POSTs /api/v1/radar/tools/orca/call with {"status": "trial", "note": ""}
    And "Trial" is pressed and the row shows a "trial" chip

  Scenario: a failed call shows why and keeps the old call
    Given the POST returns state "unavailable" with detail "ConnectError at 127.0.0.1:8730"
    When the user clicks "Adopt"
    Then the panel shows "Couldn't save your call" and the detail
    And no button is pressed

  Scenario: the sort dropdown refetches
    When the user picks "Recently added"
    Then the page fetches /api/v1/radar with sort=recent

  Scenario: rows are deduped by slug across pages
    Given page 1 has orca and the next batch repeats orca along with a new tool
    When the user clicks Next
    Then orca appears once
```

## Deferred from code review
Code review of `6cb4c19..c53b083`, 2026-11-29:
- With the "My call" filter on, a row whose call changes stays listed until the next refetch.
- Every call does a health check before it posts (one extra Radar request), as the spec asks.
- The panel's optimistic history entry has `note: ""` and Radar's `my_call_at`. It's exact until a
  note UI exists.
- The `RadarSort` type includes "signal", but the dropdown stores `undefined` for it (the backend
  default). That's harmless.
- (Re-review.) After 3 all-duplicate batches, Next quietly does nothing. The next click continues.
- (Re-review.) Coming back to a tool before its save lands can show the stale call in the new
  panel until it's reopened. The list row is correct.
- (Re-review.) `nextPage` has no tests for the 3-batch cap, a mid-loop failure, or a filter change
  mid-loop.
- (Re-review.) Telling "unknown tool" from "incompatible" relies on Radar's 404 error text starting
  with "no tool". A structured error code would be sturdier.
- (Re-review.) The `key={slug}` and slug-check guards in the panel overlap. Kept as belt and
  braces.
- **L5 [security] waived by Brent (2026-11-29):** "Waive — same as ADR-016". The call route, like
  the feed write routes, lets non-browser local clients through `reject_cross_site`.

## Files
| File | Action | Note |
|---|---|---|
| `src/secondbrain/radar/client.py` | Update | `list_tools(sort=)`, `set_call(slug, status, note)` |
| `src/secondbrain/radar/models.py` | Update | `RadarCallRequest`, `RadarCallResponse`, `RadarSort` |
| `src/secondbrain/api/radar.py` | Update | `sort` param (default signal), `POST /api/v1/radar/tools/{slug}/call` with `reject_cross_site` |
| `tests/test_radar_api.py` | Update | sort and call route scenarios |
| `tests/test_radar_client.py` | Update | `set_call` request shape and mapping |
| `tests/fixtures/radar/v1.schema.json` | Update | refreshed from Radar 004 (additive) |
| `frontend/src/lib/radar.ts` | Update | `sort` filter, `setRadarCall` |
| `frontend/src/components/radar/RadarPanel.tsx` | Update | call buttons |
| `frontend/src/components/radar/RadarTools.tsx` | Update | sort dropdown, dedupe, row update after a call |
| `frontend/src/components/radar/Radar.test.tsx` | Update | button, sort and dedupe scenarios |

Build base: 565ccb43f0cd7f0f6ec1817bf921fbab217dfb5d
