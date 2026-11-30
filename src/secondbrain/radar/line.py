"""The morning-brief Radar line (spec 010, Design §6).

The line is a status of Radar's latest *complete* daily run: the run's maturity stage finished
after its fetch, and the fetch started at most 26 hours ago. It never drives a push (ADR-015)
and ``radar_summary`` never raises.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta

from secondbrain.config import Settings
from secondbrain.radar.client import RadarClient
from secondbrain.radar.models import LEVELS, RadarChanges

logger = logging.getLogger(__name__)

FRESHNESS = timedelta(hours=26)
NONE: tuple[str | None, int] = (None, 0)


def make_client(settings: Settings) -> RadarClient:
    """The briefing's Radar client. Tests patch this."""
    return RadarClient.for_brief(settings)


def format_radar_line(changes: RadarChanges) -> tuple[str | None, int]:
    """``("Radar: 2 new · 1 → established", 3)``, or ``(None, 0)`` when nothing changed.

    Order: new, jumps by target level (Radar's level order, null as unknown), buzzing, revived,
    faded. The numbers in the line always sum to the returned count.
    """
    count = sum(
        len(x) for x in (changes.new, changes.jumps, changes.buzz, changes.revived, changes.faded)
    )
    if count == 0:
        return NONE
    segments: list[str] = []
    if changes.new:
        segments.append(f"{len(changes.new)} new")
    jumps_by_level = Counter(item.to_level or "unknown" for item in changes.jumps)
    segments += [f"{jumps_by_level[lv]} → {lv}" for lv in LEVELS if lv in jumps_by_level]
    for items, label in (
        (changes.buzz, "buzzing"),
        (changes.revived, "revived"),
        (changes.faded, "faded"),
    ):
        if items:
            segments.append(f"{len(items)} {label}")
    return "Radar: " + " · ".join(segments), count


def radar_summary(settings: Settings, now: datetime) -> tuple[str | None, int]:
    """The brief line and its change count for Radar's latest complete run. Never raises."""
    try:
        with make_client(settings) as client:
            health = client.health()
            if health.state == "disabled":
                return NONE
            if health.state != "ok" or health.data is None:
                logger.warning("Radar brief line skipped: %s (%s)", health.state, health.detail)
                return NONE
            fetch = health.data.stages.get("fetch")
            maturity = health.data.stages.get("maturity")
            if (
                fetch is None
                or fetch.last_run_at is None
                or maturity is None
                or maturity.last_run_at is None
                or maturity.last_run_at < fetch.last_run_at  # run still in progress
                or now - fetch.last_run_at > FRESHNESS  # Radar has stalled; don't repeat old news
            ):
                return NONE
            changes = client.changes_since(fetch.last_run_at)
            if changes.state != "ok" or changes.data is None:
                logger.warning("Radar brief line skipped: %s (%s)", changes.state, changes.detail)
                return NONE
            return format_radar_line(changes.data)
    except Exception:
        logger.warning("Radar brief line failed", exc_info=True)
        return NONE
