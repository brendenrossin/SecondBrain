"""Radar proxy routes (spec 010, Design §5): a read-only window over Radar's local /v1 API.

A Radar problem is never a SecondBrain 5xx: both routes answer 200 with a state the page renders.
Health is checked once per request, by the orchestrator, before any data call.
"""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Query

from secondbrain.api.dependencies import get_radar_client
from secondbrain.api.feed import reject_cross_site
from secondbrain.radar.client import RadarClient
from secondbrain.radar.models import (
    Kind,
    Level,
    MyCall,
    PageState,
    RadarCallRequest,
    RadarCallResponse,
    RadarPageResponse,
    RadarSort,
    RadarToolResponse,
)

router = APIRouter(prefix="/api/v1", tags=["radar"])

WEEK = timedelta(days=7)
BAD_CURSOR = "invalid cursor; reload the page"
# Unicode-aware like Radar's slugify; no leading "." or "_", no "/", at most 200 characters.
_SLUG = re.compile(r"[^\W_][\w-]{0,199}")


def _now() -> datetime:
    """The page clock. Tests patch it."""
    return datetime.now(UTC)


def radar_page(
    client: RadarClient,
    *,
    maturity: Level | None,
    status: MyCall | None,
    kind: Kind | None,
    q: str | None,
    cursor: str | None,
    now: datetime,
    sort: RadarSort = "signal",
) -> RadarPageResponse:
    health = client.health()
    if health.state != "ok" or health.data is None:
        return RadarPageResponse(state=cast(PageState, health.state), detail=health.detail)
    tools = client.list_tools(
        maturity=maturity, status=status, kind=kind, q=q, cursor=cursor, sort=sort
    )
    if tools.state == "bad_cursor":
        raise HTTPException(status_code=422, detail=BAD_CURSOR)
    if tools.state != "ok" or tools.data is None:
        return RadarPageResponse(state=tools.state, detail=tools.detail)
    page = RadarPageResponse(
        state="ok",
        health_ok=health.data.ok,
        tools=tools.data.tools,
        next_cursor=tools.data.next_cursor,
    )
    if cursor is None:
        week = client.changes_since(now - WEEK)
        if week.state == "ok":
            page.week = week.data
        else:
            page.week_detail = week.detail
    return page


def radar_tool(client: RadarClient, slug: str) -> RadarToolResponse:
    health = client.health()
    if health.state != "ok":
        return RadarToolResponse(state=cast(PageState, health.state), detail=health.detail)
    result = client.tool(slug)
    if result.state == "ok" and result.data is None:
        raise HTTPException(status_code=404, detail=f"no radar tool {slug!r}")
    if result.state != "ok":
        return RadarToolResponse(state=cast(PageState, result.state), detail=result.detail)
    return RadarToolResponse(state="ok", tool=result.data)


@router.get("/radar", response_model=RadarPageResponse)
async def get_radar(
    client: Annotated[RadarClient, Depends(get_radar_client)],
    maturity: Level | None = None,
    status: MyCall | None = None,
    kind: Kind | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
    sort: RadarSort = "signal",
) -> RadarPageResponse:
    """Notable tools (filtered, paged) plus the last 7 days of changes on the first page."""
    return await asyncio.to_thread(
        radar_page,
        client,
        maturity=maturity,
        status=status,
        kind=kind,
        q=q,
        cursor=cursor,
        now=_now(),
        sort=sort,
    )


def _check_slug(slug: str) -> None:
    """Refuse a malformed slug before it reaches Radar."""
    if not _SLUG.fullmatch(slug):
        raise HTTPException(status_code=422, detail=f"bad radar slug {slug!r}")


@router.get("/radar/tools/{slug}", response_model=RadarToolResponse)
async def get_radar_tool(
    slug: str, client: Annotated[RadarClient, Depends(get_radar_client)]
) -> RadarToolResponse:
    """One tool's detail card."""
    _check_slug(slug)
    return await asyncio.to_thread(radar_tool, client, slug)


def radar_call(client: RadarClient, slug: str, body: RadarCallRequest) -> RadarCallResponse:
    """Health once, then the call (spec 012). Radar refuses browser-shaped requests, so this is
    server-side httpx with no Origin or Sec-Fetch-* header."""
    health = client.health()
    if health.state != "ok":
        return RadarCallResponse(state=cast(PageState, health.state), detail=health.detail)
    result = client.set_call(slug, body.status, body.note)
    if result.state == "ok" and result.data is None:
        raise HTTPException(status_code=404, detail=f"no radar tool {slug!r}")
    if result.state != "ok":
        return RadarCallResponse(state=cast(PageState, result.state), detail=result.detail)
    return RadarCallResponse(state="ok", tool=result.data)


@router.post(
    "/radar/tools/{slug}/call",
    response_model=RadarCallResponse,
    dependencies=[Depends(reject_cross_site)],
)
async def post_radar_call(
    slug: str, body: RadarCallRequest, client: Annotated[RadarClient, Depends(get_radar_client)]
) -> RadarCallResponse:
    """Set my call on a tool (assess / trial / adopt / pass). Counts as Radar usage."""
    _check_slug(slug)
    return await asyncio.to_thread(radar_call, client, slug, body)
