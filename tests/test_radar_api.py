"""Spec 010 — Radar proxy routes (api/radar.py), with the client injected via get_radar_client."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from secondbrain.api import radar as radar_api
from secondbrain.api.dependencies import get_radar_client
from secondbrain.main import app
from tests.radar_fakes import FakeRadar, changes, detail, health, json_response, tool


@pytest.fixture
def use_radar():
    """Install a FakeRadar behind get_radar_client; returns a setter."""

    def install(fake: FakeRadar, *, enabled: bool = True) -> FakeRadar:
        def override():
            with fake.client(enabled=enabled) as c:
                yield c

        app.dependency_overrides[get_radar_client] = override
        return fake

    yield install
    app.dependency_overrides.pop(get_radar_client, None)


def _two_tools() -> dict:
    return {"tools": [tool("orca"), tool("herder")], "next_cursor": None}


def test_page_payload_on_a_healthy_radar(client, use_radar):
    fake = use_radar(
        FakeRadar({"/v1/tools": _two_tools(), "/v1/changes": changes(new=[tool("herder")])})
    )
    body = client.get("/api/v1/radar").json()
    assert (body["state"], len(body["tools"]), body["health_ok"]) == ("ok", 2, True)
    assert len(body["week"]["new"]) == 1 and body["week_detail"] is None
    assert fake.paths.count("/v1/health") == 1


def test_week_window_is_the_last_7_days(client, use_radar, monkeypatch):
    monkeypatch.setattr(
        radar_api, "_now", lambda: datetime(2026, 11, 29, 12, 0, 0, 123456, tzinfo=UTC)
    )
    fake = use_radar(FakeRadar())
    client.get("/api/v1/radar")
    sent = [r for r in fake.requests if r.url.path == "/v1/changes"][0]
    assert sent.url.params["since"] == "2026-11-22T12:00:00Z"


def test_follow_up_page_skips_the_week(client, use_radar):
    fake = use_radar(FakeRadar())
    body = client.get("/api/v1/radar", params={"cursor": "abc"}).json()
    assert [r.url.params.get("cursor") for r in fake.requests if r.url.path == "/v1/tools"] == [
        "abc"
    ]
    assert "/v1/changes" not in fake.paths
    assert body["week"] is None


def test_filters_are_forwarded(client, use_radar):
    fake = use_radar(FakeRadar())
    client.get(
        "/api/v1/radar",
        params={"maturity": "rising", "status": "trial", "kind": "harness", "q": "agent"},
    )
    params = dict([r for r in fake.requests if r.url.path == "/v1/tools"][0].url.params)
    assert params == {
        "maturity": "rising",
        "status": "trial",
        "kind": "harness",
        "q": "agent",
        "limit": "50",
        "sort": "signal",  # spec 012: hot-first by default
    }


@pytest.mark.parametrize(
    "params",
    [
        {"maturity": "lukewarm"},
        {"status": "maybe"},
        {"kind": "gadget"},
        {"q": "x" * 101},
        {"cursor": "c" * 501},
    ],
)
def test_bad_query_values_are_rejected_before_radar(client, use_radar, params):
    fake = use_radar(FakeRadar())
    assert client.get("/api/v1/radar", params=params).status_code == 422
    assert fake.requests == []


def test_100_character_search_is_accepted(client, use_radar):
    use_radar(FakeRadar())
    assert client.get("/api/v1/radar", params={"q": "x" * 100}).status_code == 200


def test_disabled_radar(client, use_radar):
    fake = use_radar(FakeRadar(), enabled=False)
    body = client.get("/api/v1/radar").json()
    assert (body["state"], body["tools"], body["week"]) == ("disabled", [], None)
    assert fake.requests == []


@pytest.mark.parametrize(
    ("fake", "state", "detail"),
    [
        (FakeRadar(raises=httpx.ConnectError("refused")), "unavailable", "ConnectError"),
        (FakeRadar({"/v1/health": httpx.Response(503)}), "unavailable", "HTTP 503"),
        (
            FakeRadar({"/v1/health": httpx.Response(404, text="Not Found")}),
            "incompatible",
            "HTTP 404",
        ),
        (FakeRadar({"/v1/health": health(schema_version=0)}), "incompatible", "schema_version 0"),
    ],
    ids=["connect-error", "503", "404", "schema-0"],
)
def test_non_ok_health_stops_the_page_before_data_calls(client, use_radar, fake, state, detail):
    use_radar(fake)
    resp = client.get("/api/v1/radar")
    body = resp.json()
    assert resp.status_code == 200
    assert (body["state"], body["tools"], body["week"]) == (state, [], None)
    assert detail in body["detail"]
    assert "/v1/tools" not in fake.paths and "/v1/changes" not in fake.paths


def test_tools_failing_after_good_health_takes_the_failing_state(client, use_radar):
    fake = use_radar(FakeRadar({"/v1/tools": httpx.Response(503)}))
    body = client.get("/api/v1/radar").json()
    assert (body["state"], body["tools"], body["week"]) == ("unavailable", [], None)
    assert "/v1/changes" not in fake.paths


def test_changes_failing_after_good_tools_keeps_the_tools(client, use_radar):
    use_radar(
        FakeRadar({"/v1/tools": _two_tools(), "/v1/changes": httpx.Response(200, text="{oops")})
    )
    body = client.get("/api/v1/radar").json()
    assert (body["state"], len(body["tools"]), body["week"]) == ("ok", 2, None)
    assert "non-JSON" in body["week_detail"]


def test_failed_radar_stage_is_a_warning_not_a_failure(client, use_radar):
    fake = use_radar(
        FakeRadar(
            {
                "/v1/health": health(ok=False),
                "/v1/tools": _two_tools(),
                "/v1/changes": changes(new=[tool()]),
            }
        )
    )
    body = client.get("/api/v1/radar").json()
    assert (body["state"], body["health_ok"], len(body["tools"]), len(body["week"]["new"])) == (
        "ok",
        False,
        2,
        1,
    )
    assert "/v1/tools" in fake.paths


def test_bad_cursor_is_a_422(client, use_radar):
    use_radar(FakeRadar({"/v1/tools": json_response({"error": "bad cursor 'zz'"}, 400)}))
    resp = client.get("/api/v1/radar", params={"cursor": "zz"})
    assert (resp.status_code, resp.json()["detail"]) == (422, "invalid cursor; reload the page")


def test_tool_detail(client, use_radar):
    fake = use_radar(FakeRadar({"/v1/tools/orca": detail()}))
    body = client.get("/api/v1/radar/tools/orca").json()
    assert (body["state"], body["tool"]["slug"]) == ("ok", "orca")
    assert fake.paths.count("/v1/health") == 1


def test_tool_detail_unknown_slug_is_404(client, use_radar):
    use_radar(FakeRadar({"/v1/tools/nope": json_response({"error": "no tool 'nope'"}, 404)}))
    resp = client.get("/api/v1/radar/tools/nope")
    assert (resp.status_code, resp.json()["detail"]) == (404, "no radar tool 'nope'")


def test_tool_detail_when_radar_is_down(client, use_radar):
    fake = use_radar(FakeRadar(raises=httpx.ConnectError("refused")))
    resp = client.get("/api/v1/radar/tools/orca")
    assert resp.status_code == 200
    assert (resp.json()["state"], resp.json()["tool"]) == ("unavailable", None)
    assert "/v1/tools/orca" not in fake.paths


def test_tool_detail_with_an_invalid_body(client, use_radar):
    broken = detail()
    del broken["slug"]
    use_radar(FakeRadar({"/v1/tools/orca": broken}))
    body = client.get("/api/v1/radar/tools/orca").json()
    assert (body["state"], body["tool"]) == ("incompatible", None)


@pytest.mark.parametrize(
    ("segment", "status"),
    [
        ("%2E%2E", 422),
        (".hidden", 422),
        ("_x", 422),
        ("orca%0A", 422),
        ("a" * 201, 422),
        ("a%2Fb", 404),
    ],
    ids=["dotdot", "dot-hidden", "underscore", "newline", "201-chars", "slash"],
)
def test_bad_slugs_never_reach_radar(client, use_radar, segment, status):
    fake = use_radar(FakeRadar())
    assert client.get(f"/api/v1/radar/tools/{segment}").status_code == status
    assert fake.requests == []


@pytest.mark.parametrize(
    ("slug", "sent"),
    [("a" * 200, "a" * 200), ("a_b", "a_b"), ("café", "caf%C3%A9")],
    ids=["200-chars", "underscore-inside", "unicode"],
)
def test_boundary_slugs_are_forwarded(client, use_radar, slug, sent):
    fake = use_radar(FakeRadar({f"/v1/tools/{slug}": detail(slug)}))
    client.get(f"/api/v1/radar/tools/{slug}")
    assert fake.requests[-1].url.raw_path.decode() == f"/v1/tools/{sent}"


@pytest.mark.parametrize(
    ("route", "orchestrator"),
    [("/api/v1/radar", "radar_page"), ("/api/v1/radar/tools/orca", "radar_tool")],
)
def test_routes_run_the_client_off_the_event_loop(
    client, use_radar, monkeypatch, route, orchestrator
):
    use_radar(FakeRadar({"/v1/tools/orca": detail()}))
    seen = []
    real = radar_api.asyncio.to_thread

    async def recording(fn, *args, **kwargs):
        seen.append((fn, args[0]))
        return await real(fn, *args, **kwargs)

    monkeypatch.setattr(radar_api.asyncio, "to_thread", recording)
    client.get(route)
    from secondbrain.radar.client import RadarClient

    assert [(fn.__name__, type(c)) for fn, c in seen] == [(orchestrator, RadarClient)]


# --- spec 012: hot-first sort and call buttons ------------------------------------------------------


def test_the_page_asks_radar_for_hot_first_by_default(client, use_radar):
    fake = use_radar(FakeRadar())
    client.get("/api/v1/radar")
    assert [r.url.params.get("sort") for r in fake.requests if r.url.path == "/v1/tools"] == [
        "signal"
    ]


def test_recent_sort_is_forwarded_and_a_bad_sort_never_reaches_radar(client, use_radar):
    fake = use_radar(FakeRadar())
    client.get("/api/v1/radar", params={"sort": "recent"})
    assert [r.url.params.get("sort") for r in fake.requests if r.url.path == "/v1/tools"] == [
        "recent"
    ]
    fake.requests.clear()
    assert client.get("/api/v1/radar", params={"sort": "stars"}).status_code == 422
    assert fake.requests == []


def _call_route(summary: dict, status: int = 200):
    def handle(request: httpx.Request) -> httpx.Response:
        return json_response(summary, status) if request.method == "POST" else httpx.Response(405)

    return handle


def test_setting_a_call_goes_through_radar_server_side(client, use_radar):
    fake = use_radar(FakeRadar({"/v1/tools/orca/call": _call_route(tool(my_call="trial"))}))
    r = client.post("/api/v1/radar/tools/orca/call", json={"status": "trial", "note": ""})
    assert r.status_code == 200
    assert (r.json()["state"], r.json()["tool"]["my_call"]) == ("ok", "trial")
    sent = [q for q in fake.requests if q.url.path == "/v1/tools/orca/call"][0]
    assert sent.method == "POST" and json.loads(sent.content) == {"status": "trial", "note": ""}
    assert sent.headers["content-type"] == "application/json"
    assert "origin" not in sent.headers and "sec-fetch-site" not in sent.headers


def test_a_cross_site_call_is_refused_before_radar(client, use_radar):
    fake = use_radar(FakeRadar())
    r = client.post(
        "/api/v1/radar/tools/orca/call",
        json={"status": "trial"},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert r.status_code == 403 and fake.requests == []


@pytest.mark.parametrize(
    ("slug", "body"),
    [
        ("orca", {"status": "maybe"}),
        ("orca", {"status": "trial", "note": "x" * 501}),
        (".bad", {"status": "trial"}),
    ],
)
def test_a_bad_call_request_never_reaches_radar(client, use_radar, slug, body):
    fake = use_radar(FakeRadar())
    assert client.post(f"/api/v1/radar/tools/{slug}/call", json=body).status_code == 422
    assert fake.requests == []


def test_a_call_on_an_unknown_tool_is_a_404(client, use_radar):
    use_radar(FakeRadar({"/v1/tools/nope/call": json_response({"error": "no tool 'nope'"}, 404)}))
    r = client.post("/api/v1/radar/tools/nope/call", json={"status": "trial"})
    assert (r.status_code, r.json()["detail"]) == (404, "no radar tool 'nope'")


@pytest.mark.parametrize(
    ("fake", "state"),
    [
        (FakeRadar(raises=httpx.ConnectError("refused")), "unavailable"),
        (
            FakeRadar(
                {"/v1/tools/orca/call": json_response({"error": "browser writes are refused"}, 403)}
            ),
            "incompatible",
        ),
    ],
    ids=["down", "refused"],
)
def test_radar_down_or_refusing_gives_a_state_not_a_5xx(client, use_radar, fake, state):
    use_radar(fake)
    r = client.post("/api/v1/radar/tools/orca/call", json={"status": "trial"})
    assert r.status_code == 200 and (r.json()["state"], r.json()["tool"]) == (state, None)
