"""Spec 010 — the Radar brief line, briefing and digest (secondbrain/radar/line.py)."""

from __future__ import annotations

import itertools
import logging
from datetime import UTC, datetime
from unittest.mock import patch

import httpx
import pytest

from secondbrain.api.briefing import _build_digest
from secondbrain.config import Settings
from secondbrain.models import BriefingResponse, BriefingTask
from secondbrain.radar import line
from secondbrain.radar.client import RadarClient
from secondbrain.radar.line import format_radar_line, radar_summary
from secondbrain.radar.models import RadarChanges
from tests.conftest import override_vault_path
from tests.radar_fakes import FakeRadar, change, changes, health, json_response, tool

NOW = datetime(2026, 11, 29, 16, 0, tzinfo=UTC)
ENABLED = Settings(_env_file=None, radar_enabled=True)  # type: ignore[call-arg]
LOGGER = "secondbrain.radar.line"


def _use(monkeypatch, fake: FakeRadar) -> FakeRadar:
    monkeypatch.setattr(
        line, "make_client", lambda s: fake.client(enabled=s.radar_enabled, brief=True)
    )
    return fake


def _changes(**lists) -> RadarChanges:
    return RadarChanges.model_validate(changes(**lists))


# --- radar_summary: the window -------------------------------------------------------------


def test_line_describes_the_latest_complete_run(monkeypatch):
    body = changes(
        new=[tool("a"), tool("b")],
        jumps=[change("c", "established")],
        faded=[change("d", "faded", "rising")],
    )
    fake = _use(monkeypatch, FakeRadar({"/v1/changes": body}))
    assert radar_summary(ENABLED, NOW) == ("Radar: 2 new · 1 → established · 1 faded", 4)
    assert fake.requests[-1].url.params["since"] == "2026-11-29T14:30:00Z"
    assert fake.paths.count("/v1/health") == 1


def test_earlier_runs_events_are_outside_the_window(monkeypatch):
    events = [("a", "2026-11-28T15:00:00Z"), ("b", "2026-11-29T15:00:00Z")]

    def filtered(request: httpx.Request) -> httpx.Response:
        since = request.url.params["since"]
        return json_response(changes(new=[tool(slug) for slug, at in events if at >= since]))

    _use(monkeypatch, FakeRadar({"/v1/changes": filtered}))
    assert radar_summary(ENABLED, NOW) == ("Radar: 1 new", 1)


def test_run_in_progress_shows_no_line(monkeypatch):
    fake = _use(
        monkeypatch,
        FakeRadar(
            {"/v1/health": health(fetch="2026-11-30T14:30:00Z", maturity="2026-11-29T14:36:00Z")}
        ),
    )
    assert radar_summary(ENABLED, datetime(2026, 11, 30, 14, 40, tzinfo=UTC)) == (None, 0)
    assert "/v1/changes" not in fake.paths


@pytest.mark.parametrize(
    ("now", "shown"),
    [
        (datetime(2026, 11, 30, 16, 29, tzinfo=UTC), True),
        (datetime(2026, 11, 30, 16, 31, tzinfo=UTC), False),
    ],
)
def test_26_hour_freshness_boundary(monkeypatch, now, shown):
    fake = _use(monkeypatch, FakeRadar({"/v1/changes": changes(new=[tool()])}))
    result = radar_summary(ENABLED, now)
    assert (result != (None, 0)) is shown
    assert ("/v1/changes" in fake.paths) is shown


@pytest.mark.parametrize(
    "stages",
    [
        {},
        {"fetch": {"last_ok_at": None, "last_status": None, "last_run_at": None}},
        {"fetch": {"last_ok_at": None, "last_status": "ok", "last_run_at": "2026-11-29T14:30:00Z"}},
    ],
    ids=["empty", "fetch-null", "maturity-missing"],
)
def test_missing_stage_data_shows_no_line(monkeypatch, stages):
    fake = _use(monkeypatch, FakeRadar({"/v1/health": health(stages=stages)}))
    assert radar_summary(ENABLED, NOW) == (None, 0)
    assert "/v1/changes" not in fake.paths


def test_since_is_normalised_to_whole_utc_seconds(monkeypatch):
    fake = _use(monkeypatch, FakeRadar({"/v1/health": health(fetch="2026-11-29T14:30:00.5+00:00")}))
    radar_summary(ENABLED, NOW)
    assert fake.requests[-1].url.params["since"] == "2026-11-29T14:30:00Z"


def test_changes_failing_after_good_health_shows_no_line(monkeypatch, caplog):
    _use(monkeypatch, FakeRadar({"/v1/changes": httpx.Response(503)}))
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert radar_summary(ENABLED, NOW) == (None, 0)
    assert len([r for r in caplog.records if r.name == LOGGER]) == 1


def test_unavailable_logs_one_warning(monkeypatch, caplog):
    _use(monkeypatch, FakeRadar(raises=httpx.ConnectError("refused")))
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert radar_summary(ENABLED, NOW) == (None, 0)
    assert [r.levelno for r in caplog.records if r.name == LOGGER] == [logging.WARNING]


def test_failed_stage_still_produces_a_line(monkeypatch):
    _use(
        monkeypatch,
        FakeRadar({"/v1/health": health(ok=False), "/v1/changes": changes(new=[tool()])}),
    )
    assert radar_summary(ENABLED, NOW) == ("Radar: 1 new", 1)


def test_disabled_radar_logs_nothing(monkeypatch, caplog):
    fake = _use(monkeypatch, FakeRadar())
    disabled = Settings(_env_file=None, radar_enabled=False)  # type: ignore[call-arg]
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert radar_summary(disabled, NOW) == (None, 0)
    assert [r for r in caplog.records if r.name == LOGGER] == []
    assert fake.requests == []


def test_naive_last_run_at_never_raises(monkeypatch, caplog):
    _use(
        monkeypatch,
        FakeRadar(
            {"/v1/health": health(fetch="2026-11-29T14:30:00", maturity="2026-11-29T14:36:00")}
        ),
    )
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert radar_summary(ENABLED, NOW) == (None, 0)
    assert len([r for r in caplog.records if r.name == LOGGER]) == 1


# --- format_radar_line ---------------------------------------------------------------------


def test_full_segment_order():
    c = _changes(
        new=[tool()],
        jumps=[change("a", "rising")],
        buzz=[change("b", "hot", "rising")],
        revived=[change("c", "rising", "faded")],
        faded=[change("d", "faded", "rising")],
    )
    assert format_radar_line(c) == (
        "Radar: 1 new · 1 → rising · 1 buzzing · 1 revived · 1 faded",
        5,
    )


def test_jumps_grouped_by_target_level_in_level_order():
    c = _changes(
        jumps=[
            change("a", "established"),
            change("b", "hot"),
            change("c", "established"),
            change("d", None),
        ],
        buzz=[change("e", "hot", "rising")],
    )
    assert format_radar_line(c) == ("Radar: 1 → hot · 2 → established · 1 → unknown · 1 buzzing", 5)


def test_no_changes_means_no_line():
    assert format_radar_line(_changes()) == (None, 0)


_JUMP_LEVELS = ["hot", "rising", "established", "faded", "unknown", None]


def _sum_cases():
    for n_new, n_buzz, n_rev, n_faded in itertools.product(range(3), repeat=4):
        for jumps in itertools.chain.from_iterable(
            itertools.combinations_with_replacement(_JUMP_LEVELS, k) for k in range(3)
        ):
            yield n_new, list(jumps), n_buzz, n_rev, n_faded


def test_line_counts_sum_to_total():
    """Exhaustive table over 0–2 items per list and every jump level (stands in for Hypothesis)."""
    cases = 0
    for n_new, jumps, n_buzz, n_rev, n_faded in _sum_cases():
        c = _changes(
            new=[tool(f"n{i}") for i in range(n_new)],
            jumps=[change(f"j{i}", lv) for i, lv in enumerate(jumps)],
            buzz=[change(f"b{i}", "hot", "rising") for i in range(n_buzz)],
            revived=[change(f"r{i}", "rising", "faded") for i in range(n_rev)],
            faded=[change(f"f{i}", "faded", "rising") for i in range(n_faded)],
        )
        text, count = format_radar_line(c)
        assert count == n_new + len(jumps) + n_buzz + n_rev + n_faded
        assert (text is None) == (count == 0)
        if text is not None:
            numbers = [
                int(seg.split(" ", 1)[0]) for seg in text.removeprefix("Radar: ").split(" · ")
            ]
            assert sum(numbers) == count
        cases += 1
    assert cases == 81 * 28


# --- the briefing and digest ---------------------------------------------------------------


@pytest.fixture
def vault(tmp_path):
    """A fixture vault and a fresh briefing cache (a new dict per test, so nothing leaks)."""
    (tmp_path / "00_Daily").mkdir()
    with (
        override_vault_path(tmp_path),
        patch("secondbrain.api.briefing._cache", {"data": None, "ts": 0.0}),
    ):
        yield tmp_path


def _enabled_fake(monkeypatch, fake: FakeRadar) -> FakeRadar:
    monkeypatch.setattr(line, "make_client", lambda _s: fake.client(enabled=True, brief=True))
    return fake


def _complete_recent_run() -> dict:
    """Health for a run that finished an hour ago (relative to the real clock the briefing uses)."""
    from datetime import timedelta

    started = datetime.now(UTC) - timedelta(hours=1)
    return health(fetch=started.isoformat(), maturity=(started + timedelta(minutes=5)).isoformat())


@pytest.mark.usefixtures("vault")
def test_briefing_carries_the_line(monkeypatch, client):
    _enabled_fake(
        monkeypatch,
        FakeRadar(
            {
                "/v1/health": _complete_recent_run(),
                "/v1/changes": changes(new=[tool("a"), tool("b")]),
            }
        ),
    )
    body = client.get("/api/v1/briefing").json()
    assert (body["radar_line"], body["radar_changes"]) == ("Radar: 2 new", 2)


@pytest.mark.usefixtures("vault")
def test_briefing_cache_covers_radar(monkeypatch, client):
    fake = _enabled_fake(
        monkeypatch,
        FakeRadar({"/v1/health": _complete_recent_run(), "/v1/changes": changes(new=[tool()])}),
    )
    client.get("/api/v1/briefing")
    client.get("/api/v1/briefing")
    assert fake.paths == ["/v1/health", "/v1/changes"]


@pytest.mark.usefixtures("vault")
def test_radar_down_leaves_the_briefing_intact(monkeypatch, client):
    def build() -> dict:
        with patch("secondbrain.api.briefing._cache", {"data": None, "ts": 0.0}):
            return client.get("/api/v1/briefing").json()

    baseline = build()  # conftest: a disabled client
    _enabled_fake(monkeypatch, FakeRadar(raises=httpx.ConnectError("refused")))
    down = build()
    assert (down["radar_line"], down["radar_changes"]) == (None, 0)
    assert down == baseline


@pytest.mark.usefixtures("vault")
def test_radar_disabled_makes_no_call_from_the_briefing(monkeypatch, client):
    fake = FakeRadar()
    monkeypatch.setattr(line, "make_client", lambda s: RadarClient.for_brief(s, fake.transport()))
    body = client.get("/api/v1/briefing").json()
    assert body["radar_line"] is None
    assert fake.requests == []


@pytest.mark.usefixtures("vault")
@pytest.mark.parametrize("fault", ["make_client", "naive", "format"])
def test_internal_errors_never_reach_the_briefing(monkeypatch, client, caplog, fault):
    if fault == "make_client":

        def boom(_settings):
            raise RuntimeError("boom")

        monkeypatch.setattr(line, "make_client", boom)
    elif fault == "naive":
        _enabled_fake(
            monkeypatch,
            FakeRadar(
                {"/v1/health": health(fetch="2026-11-29T14:30:00", maturity="2026-11-29T14:36:00")}
            ),
        )
    else:
        _enabled_fake(monkeypatch, FakeRadar({"/v1/health": _complete_recent_run()}))

        def bad_format(_changes):
            raise ValueError("bad")

        monkeypatch.setattr(line, "format_radar_line", bad_format)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        resp = client.get("/api/v1/briefing")
    assert resp.status_code == 200
    assert (resp.json()["radar_line"], resp.json()["radar_changes"]) == (None, 0)
    assert len([r for r in caplog.records if r.name == LOGGER]) == 1


def _briefing(*, overdue: int = 0, feed: dict[str, int] | None = None, radar: int = 0):
    task = BriefingTask(
        text="x",
        category="c",
        sub_project="",
        due_date="2026-01-01",
        days_open=3,
        first_date="2026-01-01",
    )
    return BriefingResponse(
        today="2026-11-29",
        today_display="Sunday",
        overdue_tasks=[task] * overdue,
        due_today_tasks=[],
        aging_followups=[],
        yesterday_context=None,
        today_context=None,
        today_events=[],
        total_open=overdue,
        feed_counts=feed or {},
        radar_line="Radar: …" if radar else None,
        radar_changes=radar,
    )


def test_digest_adds_radar_after_feed_segments_without_counting_it():
    d = _build_digest(_briefing(overdue=1, feed={"ai": 2, "general": 1}, radar=3))
    assert d.body == "1 overdue · 2 AI updates · 1 more · 3 on Radar"
    assert d.count == 4


def test_radar_alone_never_makes_the_digest_notify():
    d = _build_digest(_briefing(radar=3))
    assert (d.body, d.count) == ("All clear — nothing needs attention.", 0)
