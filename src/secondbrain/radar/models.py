"""Pydantic mirrors of Radar's v1 read API, plus SecondBrain's Radar response shapes (spec 010).

The mirrors follow ``docs/api/v1.schema.json`` in the Radar repo (a copy is committed at
``tests/fixtures/radar/v1.schema.json`` and checked by ``secondbrain.radar.contract``). They use
``extra="ignore"`` so additive Radar fields never break SecondBrain; a missing, mistyped or
wrongly nulled field fails validation, which the client maps to the ``incompatible`` state.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# Radar's DB migration level (its SQLite user_version), not a contract version. Higher is fine.
RADAR_MIN_SCHEMA_VERSION = 1

Level = Literal["hot", "rising", "established", "faded", "unknown"]
MyCall = Literal["assess", "trial", "adopt", "pass"]
Kind = Literal["tool", "harness", "addon", "library", "technique", "talk", "other"]

LEVELS: tuple[Level, ...] = ("hot", "rising", "established", "faded", "unknown")

RadarState = Literal["ok", "disabled", "unavailable", "incompatible", "bad_cursor"]
PageState = Literal["ok", "disabled", "unavailable", "incompatible"]
RadarSort = Literal[
    "recent", "signal"
]  # Radar spec 004; signal = hot, rising, established, then stars


class _Mirror(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RadarStageHealth(_Mirror):
    last_ok_at: datetime | None
    last_status: str | None
    last_run_at: datetime | None


class RadarHealth(_Mirror):
    ok: bool
    schema_version: int
    stages: dict[str, RadarStageHealth]
    github_token: bool


class RadarToolSummary(_Mirror):
    slug: str
    name: str
    kind: Kind | None
    repo: str | None
    note: str
    url: str | None
    origin: str  # Radar's enum is discovered|seed|manual; a new origin must not break the page
    notable: bool
    maturity: Level | None
    maturity_since: datetime | None
    my_call: MyCall | None
    my_call_at: datetime | None
    stars: int | None
    stars_delta_7d: int | None
    independent_sources: int
    distinct_weeks: int
    first_seen_at: date | None
    last_seen_at: date | None


class RadarSighting(_Mirror):
    source_id: str
    url: str
    seen_at: date
    trusted: bool
    signal: dict[str, int]


class RadarMaturityEvent(_Mirror):
    """Loose: Radar leaves history entries untyped, so the contract test can't cover them."""

    at: str | None = None
    kind: str | None = None
    from_level: str | None = None
    to_level: str | None = None


class RadarCallEvent(_Mirror):
    """Loose, like RadarMaturityEvent."""

    at: str | None = None
    status: str | None = None
    note: str | None = None
    actor: str | None = None


class RadarToolDetail(RadarToolSummary):
    aliases: list[str]
    facts: dict[str, Any]
    maturity_history: list[RadarMaturityEvent]
    my_call_history: list[RadarCallEvent]
    sightings: list[RadarSighting]
    sightings_total: int
    untrusted: dict[str, list[dict[str, Any]]]  # third-party text only; render as text


class RadarToolPage(_Mirror):
    tools: list[RadarToolSummary]
    next_cursor: str | None


class RadarChangeItem(_Mirror):
    tool: RadarToolSummary
    from_level: Level | None
    to_level: Level | None
    at: datetime


class RadarChanges(_Mirror):
    since: datetime
    until: datetime
    new: list[RadarToolSummary]
    jumps: list[RadarChangeItem]
    buzz: list[RadarChangeItem]
    faded: list[RadarChangeItem]
    revived: list[RadarChangeItem]


@dataclass(frozen=True)
class RadarResult[T]:
    """What every RadarClient method returns. ``data`` is set only when ``state == "ok"``."""

    state: RadarState
    data: T | None = None
    detail: str | None = None


class RadarPageResponse(BaseModel):
    """GET /api/v1/radar."""

    state: PageState
    detail: str | None = None
    health_ok: bool | None = None
    tools: list[RadarToolSummary] = []
    next_cursor: str | None = None
    week: RadarChanges | None = None
    week_detail: str | None = None


class RadarToolResponse(BaseModel):
    """GET /api/v1/radar/tools/{slug}."""

    state: PageState
    detail: str | None = None
    tool: RadarToolDetail | None = None


class RadarCallRequest(BaseModel):
    """POST /api/v1/radar/tools/{slug}/call (spec 012)."""

    model_config = ConfigDict(extra="forbid")

    status: MyCall
    note: str = Field(default="", max_length=500)


class RadarCallResponse(BaseModel):
    """The tool after the call, or the state when Radar couldn't take it."""

    state: PageState
    detail: str | None = None
    tool: RadarToolSummary | None = None
