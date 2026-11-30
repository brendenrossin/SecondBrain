---
id: 009
title: SSRF guard in the content fetcher
project: second-brain
tier: quick
status: Implemented
version: 0.1.1
created: '2026-11-29'
updated: '2026-11-29'
tags:
- security
- klib
- feed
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
# 009 — SSRF guard in the content fetcher

## Intent
The KLIB-1 content fetcher (`src/secondbrain/ingestion/fetcher.py`) fetches any http(s) URL with
`httpx.get(follow_redirects=True)` and never checks where the host resolves. `/wiki/ingest` has
always had this gap; spec 006 widened it, because a URL from a third-party RSS entry can now reach
the fetcher when Brent taps Save. A hostile entry (or a public URL that redirects) could point at
`127.0.0.1`, the LAN or the tailnet and have the response compiled into a vault page. The automated
security review of spec 006 flagged this.

"Fixed" means every HTTP request the fetcher makes — the initial URL and each redirect hop, for web
articles, PDFs and YouTube subtitle files — first resolves the host and refuses unless **every**
resolved address is public (`ipaddress` `is_global`; IPv4-mapped IPv6 is judged by its IPv4 form).
Redirects are followed by hand, at most 5 hops, each re-checked. A refusal raises
`BlockedURLError` (a `ValueError`) whose message starts `blocked: non-public address`, so the
ingestion job fails with that message — on `/wiki/ingest` (polled job status) and on the feed save
path (failed save with Retry). The guard lives in the fetcher, so both callers get it from one
place.

Decided with Brent (2026-11-29, "defaults are fine"):
- Scope is `ingestion/fetcher.py` only. The feed RSS fetcher (`feed/fetch.py`) is out of scope:
  those URLs are ones Brent configured himself.
- `100.64.0.0/10` is not global, so tailnet hosts are blocked too. No allowlist setting.
- DNS rebinding (check passes, connect resolves elsewhere) is an accepted gap: no IP pinning or
  custom transport for a single-user, tap-only path.
- yt-dlp is not wrapped: `detect_content_type` only routes YouTube hosts to it.
- Post-build review fixes (2026-11-29): the guard resolves httpx's own IDNA-2008 `raw_host`;
  NAT64 (`64:ff9b::/96`) and IPv4-compatible (`::/96`) forms are judged by the IPv4 they wrap;
  a malformed redirect `Location` is a `ValueError`; a skipped subtitle fetch is logged.
- Code review fixes (witt-verify, 2026-11-29):
  - Bodies are streamed. A declared `Content-Length` over the cap is refused before reading, the
    read is cut off past the cap (5 MB pages and subtitles, 10 MB PDFs), and redirect bodies are
    never read.
  - Only `gzip, deflate` is requested, and any other `Content-Encoding` (brotli, zstd), or more
    than one layer (`gzip, gzip`), is refused unread: those can expand a few hundred bytes into
    GBs in one decode, past the cap.
  - `FETCH_DEADLINE` (90 s) is checked per hop and per chunk. **Accepted limit:** httpx has no
    total timeout, so a server dripping its headers is bounded only by the 30 s per-read timeout.
  - `fec0::/10` (deprecated site-local) is denied. Tests pin the NAT64 local-use, Teredo, 6to4
    and site-local ranges, so a Python downgrade can't quietly loosen the guard.
  - yt-dlp runs with `allowed_extractors=["youtube"]`, so its generic extractor never fetches.

Deviation from the scoping answer: the blocked case surfaces as a failed job, not a synchronous 422
on `/wiki/ingest`. A synchronous check would add DNS lookups to the request handler and to every
existing hermetic endpoint test, for no user-visible gain (the UI shows the job error either way).

## Acceptance Criteria
```gherkin
Feature: The content fetcher only talks to public addresses

  Scenario: A public URL is fetched as before
    Given "example.com" resolves only to a public address
    When the fetcher fetches "https://example.com/post"
    Then the article is returned
    And exactly one GET was sent, with redirects not auto-followed

  Scenario Outline: A URL whose host is not public is refused before any request
    Given the host resolves to <address>
    When the fetcher fetches a URL on that host
    Then BlockedURLError is raised with a message starting "blocked: non-public address"
    And no GET was sent

    Examples:
      | address        |
      | 127.0.0.1      |
      | 10.0.0.5       |
      | 192.168.1.10   |
      | 169.254.169.254|
      | 100.100.100.100|
      | ::1            |
      | fe80::1        |
      | ::ffff:127.0.0.1 |

  Scenario: One non-public address among several is enough to refuse
    Given the host resolves to a public address and to 10.0.0.5
    When the fetcher fetches a URL on that host
    Then BlockedURLError is raised and no GET was sent

  Scenario: A redirect to a non-public host is refused
    Given a public URL that answers 302 with Location "http://127.0.0.1:8000/api/v1/health"
    When the fetcher fetches the public URL
    Then BlockedURLError is raised
    And the redirect target was never requested

  Scenario: Public redirects are followed by hand
    Given a public URL that answers 301 with a relative Location "/final"
    And the final URL answers 200
    When the fetcher fetches the first URL
    Then the content of the final URL is returned and final_url is the final URL

  Scenario: Redirect loops stop after 5 hops
    Given a public URL that redirects to itself forever
    When the fetcher fetches it
    Then a ValueError mentioning "too many redirects" is raised after 6 GETs at most

  Scenario: A redirect to a non-http scheme is refused
    Given a public URL that answers 302 with Location "file:///etc/passwd"
    When the fetcher fetches it
    Then a ValueError is raised and no further request is made

  Scenario: An unresolvable host fails cleanly
    Given the host does not resolve
    When the fetcher fetches a URL on it
    Then a ValueError mentioning "cannot resolve" is raised

  Scenario: PDFs and YouTube subtitles go through the same guard
    Given a PDF URL, or a YouTube subtitle URL, whose host resolves to 127.0.0.1
    When the fetcher fetches it
    Then no GET is sent to that host

  Scenario: A blocked feed save shows as a failed save
    Given the fetcher raises BlockedURLError inside an ingestion job
    When the job finishes
    Then the job is FAILED with the "blocked: non-public address" message as its error
```

## Risks & Open Questions
- DNS rebinding between the check and the connect is accepted (see Intent). `socket.getaddrinfo`
  has no explicit timeout; the OS resolver bounds it.

### Deferred from code review
- Quality nits: `check_public_url` catches `UnicodeError`, which can't happen once `raw_host` is ASCII; an http↔https switch between hops is allowed silently.

## Implementation Plan
- [x] 1.1 Add `BlockedURLError`, `check_public_url(url)` and `_safe_get(url, *, timeout)` to
  `fetcher.py`; route `fetch_web_article`, `fetch_pdf` and the subtitle fetch through `_safe_get`.
  Done signal: `uv run python -m pytest tests/test_fetcher.py -q` green with the new guard tests.
- [x] 1.2 Pipeline test: a fetcher raising `BlockedURLError` leaves the job FAILED with that message.
  Done signal: `uv run python -m pytest tests/test_ingestion_pipeline.py -q` green.
- [x] 1.3 Full checks. Done signal: `uv run python -m pytest -q`, `uv run ruff check src tests`,
  `uv run ruff format --check src tests`, `uv run mypy src` all clean.
- [x] R.1 Restart the API on the branch. Done signal: `/health` returns ok.

## Files
| File | Action | Note |
|---|---|---|
| `src/secondbrain/ingestion/fetcher.py` | Update | `BlockedURLError`, `check_public_url`, `_safe_get`; three call sites use it |
| `tests/test_fetcher.py` | Update | guard, redirect, PDF and subtitle scenarios with a fake resolver and fake `httpx.stream` |
| `tests/test_ingestion_pipeline.py` | Update | blocked fetch → FAILED job with the message |

Build base: 7b17fa7cfb819eb867efc37288044182afa93bbe
