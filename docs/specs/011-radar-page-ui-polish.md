---
id: '011'
title: Radar page UI polish
project: second-brain
tier: quick
status: Implemented
version: 0.3.0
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
# 011 — Radar page UI polish

## Intent
Brent looked at the live `/radar` page (spec 010) on his phone and desktop, and it reads as raw
data rather than a radar:
- "Last 7 days" is a vertical list of 17 names that fills the first screen.
- Rows are a bare name followed by a run of empty "—" / "unknown" chips, with nothing saying what
  the tool is.
- The detail card prints raw ISO timestamps and empty `— → —` history events.
- On the phone, the filters take a big unlabelled block and each row wraps onto two lines.

v0.2.0 (2026-11-29), after Brent's first look:
- The layout is list and detail, 60/40, like VS Code's extensions view. The list is on the left; a
  sticky decision panel on the right shows the name, links, stats, what it is, your call, history
  and sightings. On the phone, the panel opens full screen with Back.
- Filters are one toolbar: search plus "Any maturity / Any call / Any kind" dropdowns.
- "Last 7 days" is renamed "New & moving", gets a one-line caption, and its chips open the panel.
- Out of scope here, tracked in ADR-009 (Radar): hot/rising-first sort and setting my call (a
  Radar API spec, then a SecondBrain follow-up), and the "what it is / why / solo or work" text
  (Radar spec 002).

v0.3.0, after Brent's second look:
- "New & moving" is one clean line of at most 10 names, each with a coloured dot (not bordered
  tags). The line fades out at the right, and "+N more" is pinned there.
- The list pages 10 rows at a time with Prev / Next and an "a–b of N(+)" label. Radar still sends
  50 rows per request. Next fetches Radar's next batch when the page runs past the loaded rows; it
  fills a short page first and only advances when rows exist beyond it. This replaces spec 010's
  "Load more", and the spec 010 race rules (stale-generation drop, no double fetch, a bad cursor
  keeps the rows) still apply to Next.

Fixed means:
- "New & moving" is one line of at most 10 names, then "+N more" (v0.3.0).
- Rows show only the signals that exist, plus a one-line subtitle (the repo, or the source domain)
  and the 7-day star change.
- Filters are one compact toolbar row.
- The card shows readable dates and skips empty history events.

This is frontend-only and needs no API or Radar change. Ordering stays Radar's, because
`/v1/tools` had no sort parameter at the time. Hot-first ordering came later, with Radar spec 004
and SecondBrain spec 012. This spec supersedes
spec 010's row-placeholder scenarios ("unknown", "—").

## Acceptance Criteria
```gherkin
Feature: Radar page UI polish (frontend, vitest + Testing Library)

  Scenario: New & moving is a compact chip strip
    Given week.new has 12 tools
    When the Radar page renders
    Then the "New & moving" section shows 10 tool names and a "+2 more" button
    And clicking "+2 more" shows all 12 and a "Show less" button

  Scenario: a small week shows every chip and no toggle
    Given week.new has 3 tools
    When the Radar page renders
    Then 3 tool chips are shown and there is no "more" button

  Scenario: jumps read as one chip each
    Given week has 1 jump of "Orca" to "established"
    When the Radar page renders
    Then a chip reads "Orca → established"

  Scenario: rows show only the signals that exist
    Given a tool with kind null, my_call null and maturity null
    When the Radar page renders
    Then its row has no "—" text and no "unknown" chip

  Scenario: rows keep real signals
    Given a tool with kind "harness", maturity "hot" and my_call "trial"
    When the Radar page renders
    Then its row shows "harness", "hot" and "trial"

  Scenario: an unknown maturity is a quiet marker, not a chip
    Given a tool with maturity "unknown"
    When the Radar page renders
    Then its row has no "unknown" chip
    And the row's maturity marker has the accessible label "maturity unknown"

  Scenario Outline: the row subtitle says where the tool lives
    Given a tool with repo <repo> and url <url>
    When the Radar page renders
    Then its row subtitle is "<subtitle>"

    Examples:
      | repo          | url                                  | subtitle           |
      | "x/orca"      | "https://github.com/x/orca"          | x/orca             |
      | null          | "https://www.latent.space/p/artcraft" | latent.space       |
      | null          | null                                 | (no subtitle)      |
      | null          | "javascript:alert(1)"                | (no subtitle)      |

  Scenario Outline: stars show the 7-day change
    Given a tool with stars <stars> and stars_delta_7d <delta>
    When the Radar page renders
    Then its row shows "<text>"

    Examples:
      | stars | delta | text         |
      | 8215  | 120   | ★8.2k +120   |
      | 467   | 0     | ★467         |
      | 82157 | null  | ★82k         |

  Scenario: the list pages ten rows at a time
    Given 23 tools and no cursor
    When the Radar page renders
    Then 10 rows and "1–10 of 23" are shown
    And clicking Next twice shows 3 rows and "21–23 of 23" with Next disabled
    And Prev shows the second page again without any request to Radar

  Scenario: Next fills a short page from Radar's next batch before advancing
    Given the first page has 1 tool and next_cursor "c1", with the "hot" maturity filter set
    When the user clicks Next
    Then the request carries maturity=hot and cursor=c1
    And both rows show on page 1 and the pager disappears

  Scenario: no pager when everything fits on one page
    Given 1 tool and no cursor
    Then there is no "Pages" navigation

  Scenario: search and labelled dropdowns share one toolbar
    When the Radar page renders
    Then the search landmark holds a "Search Radar" box and "Maturity", "My call" and "Kind" dropdowns
    And they read "Any maturity", "Any call" and "Any kind" by default

  Scenario: a selected row opens the decision panel; Back closes it
    Given the panel shows "Select a tool…"
    When the user clicks the "Orca" row
    Then the row is marked pressed
    And the "Tool details" panel shows the heading "Orca", the note, and Stars, Sources and Weeks seen
    And clicking "Back" returns the panel to "Select a tool…"

  Scenario: a tool without a note says a summary is coming
    Given a tool detail with note "" and my_call null
    When the user selects it
    Then the panel shows "No summary yet" and "Not decided"

  Scenario: a New & moving chip opens the panel
    Given week.new has tool "Herder"
    When the user clicks the "Herder" chip
    Then the panel shows the heading "Herder"

  Scenario: the detail card shows readable dates and skips empty history
    Given a tool detail whose maturity history is [{at "2026-11-30T00:38:34Z", from null, to null}, {at "2026-11-20T10:00:00Z", from "unknown", to "hot"}]
    When the user selects the row
    Then the card shows "Nov 20, 2026 · unknown → hot"
    And no history line reads "— → —"
    And the raw text "2026-11-30T00:38:34" is not shown

  Scenario: rows show a short last-seen date
    Given a tool last seen "2026-11-21"
    When the Radar page renders
    Then its row shows "Nov 21" and not "2026"

  Scenario Outline: the detail card links to the tool itself
    Given a tool detail with url <url>
    When the user selects the row
    Then the card <result>

    Examples:
      | url                          | result                                                          |
      | "https://github.com/x/orca"  | has a link "Open github.com/x/orca" with rel "noopener noreferrer nofollow" |
      | null                         | has no "Open" link                                              |
      | "javascript:alert(1)"        | has no "Open" link                                              |

  Scenario: a history with only empty events hides the section
    Given a tool detail whose only maturity event has from null and to null
    When the user selects the row
    Then there is no "Maturity history" heading
```

## Deferred from code review
Code review of `6cb4c19..c53b083`, 2026-11-29:
- The phone's full-screen panel doesn't move focus into itself, close on Escape, or lock the
  scroll behind it.

## Files
| File | Action | Note |
|---|---|---|
| `frontend/src/components/radar/RadarWeek.tsx` | Update | one line of at most 10 names, then "+N more" |
| `frontend/src/components/radar/RadarPanel.tsx` | New | the decision panel and its desktop/phone frame |
| `frontend/src/components/radar/RadarTools.tsx` | Update | rows (hide empties, subtitle, stars delta), labelled and collapsible filters, card dates and empty-event skip |
| `frontend/src/lib/radar.ts` | Update | `toolSubtitle`, `formatStars`, `formatDate`, `formatShortDate` helpers |
| `frontend/src/components/radar/Radar.test.tsx` | Update | spec 011 scenarios; spec 010 placeholder scenario replaced |

Build base: 6cb4c191b2d23913cfebc4d6c7bad2e59e0db517
