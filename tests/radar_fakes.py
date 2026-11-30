"""Spec 010 test kit: a recording fake Radar on httpx.MockTransport (never a real socket)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

from secondbrain.config import Settings
from secondbrain.radar.client import RadarClient

ORIGIN = "http://127.0.0.1:8730"


def tool(slug: str = "orca", **over: Any) -> dict[str, Any]:
    """A Radar v1 ToolSummary."""
    base: dict[str, Any] = {
        "slug": slug,
        "name": slug.capitalize(),
        "kind": "harness",
        "repo": None,
        "note": "",
        "url": f"https://github.com/x/{slug}",
        "origin": "seed",
        "notable": True,
        "maturity": "hot",
        "maturity_since": None,
        "my_call": None,
        "my_call_at": None,
        "stars": 120,
        "stars_delta_7d": 15,
        "independent_sources": 2,
        "distinct_weeks": 3,
        "first_seen_at": "2026-11-01",
        "last_seen_at": "2026-11-28",
    }
    base.update(over)
    return base


def detail(slug: str = "orca", **over: Any) -> dict[str, Any]:
    """A Radar v1 ToolDetail."""
    base = tool(slug) | {
        "aliases": [],
        "facts": {},
        "maturity_history": [],
        "my_call_history": [],
        "sightings": [],
        "sightings_total": 0,
        "untrusted": {"sightings": []},
    }
    base.update(over)
    return base


def stage(last_run_at: str | None = "2026-11-29T14:30:00Z", status: str = "ok") -> dict[str, Any]:
    return {"last_ok_at": last_run_at, "last_status": status, "last_run_at": last_run_at}


def health(
    *,
    ok: bool = True,
    schema_version: int = 1,
    fetch: str | None = "2026-11-29T14:30:00Z",
    maturity: str | None = "2026-11-29T14:36:00Z",
    stages: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if stages is None:
        stages = {
            "fetch": stage(fetch),
            "resolve": stage(fetch),
            "enrich": stage(fetch),
            "maturity": stage(maturity),
            "digest": stage(None),
        }
    return {"ok": ok, "schema_version": schema_version, "stages": stages, "github_token": True}


def change(slug: str, to_level: str | None, from_level: str | None = "unknown") -> dict[str, Any]:
    return {
        "tool": tool(slug),
        "from_level": from_level,
        "to_level": to_level,
        "at": "2026-11-29T14:35:00Z",
    }


def changes(**lists: list[dict[str, Any]]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "since": "2026-11-22T12:00:00Z",
        "until": "2026-11-29T12:00:00Z",
        "new": [],
        "jumps": [],
        "buzz": [],
        "faded": [],
        "revived": [],
    }
    body.update(lists)
    return body


Handler = Callable[[httpx.Request], httpx.Response]


def json_response(body: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status, content=json.dumps(body).encode(), headers={"content-type": "application/json"}
    )


class FakeRadar:
    """Routes by path; records every request. Unrouted paths answer 404 like Radar."""

    def __init__(self, routes: dict[str, Any] | None = None, *, raises: Exception | None = None):
        self.routes: dict[str, Any] = {
            "/v1/health": health(),
            "/v1/tools": {"tools": [tool()], "next_cursor": None},
            "/v1/changes": changes(),
        }
        self.routes.update(routes or {})
        self.raises = raises
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        route = self.routes.get(request.url.path)
        if route is None:
            return httpx.Response(404, text="Not Found")
        if isinstance(route, httpx.Response):
            return route
        if callable(route):
            return route(request)
        return json_response(route)

    @property
    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    def client(self, *, enabled: bool = True, brief: bool = False) -> RadarClient:
        settings = Settings(_env_file=None, radar_enabled=enabled)  # type: ignore[call-arg]
        factory = RadarClient.for_brief if brief else RadarClient.for_page
        return factory(settings, self.transport())
