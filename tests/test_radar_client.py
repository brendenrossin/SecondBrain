"""Spec 010 — Radar client (secondbrain/radar/client.py), on httpx.MockTransport only."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

import httpx
import pytest

from secondbrain.config import Settings
from secondbrain.radar import client as client_mod
from secondbrain.radar.client import RadarClient
from tests.radar_fakes import FakeRadar, changes, detail, health, json_response, tool

SINCE = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _reset_schema_log():
    client_mod.reset_schema_log()
    yield
    client_mod.reset_schema_log()


def test_healthy_radar_returns_parsed_tools():
    result = FakeRadar().client().list_tools()
    assert result.state == "ok"
    assert result.data is not None
    assert [t.slug for t in result.data.tools] == ["orca"]
    assert result.data.tools[0].maturity == "hot"


def test_data_methods_do_not_call_health():
    fake = FakeRadar({"/v1/tools/orca": detail()})
    c = fake.client()
    c.list_tools()
    c.tool("orca")
    c.changes_since(SINCE)
    assert "/v1/health" not in fake.paths


def test_unknown_maturity_and_unseen_origin_parse():
    fake = FakeRadar(
        {"/v1/tools": {"tools": [tool(maturity="unknown", origin="imported")], "next_cursor": None}}
    )
    assert fake.client().list_tools().state == "ok"


def test_requests_use_get_host_and_filters():
    fake = FakeRadar()
    fake.client().list_tools(maturity="hot", q="mcp")
    assert all(r.method == "GET" and r.headers["host"] == "127.0.0.1" for r in fake.requests)
    params = dict(fake.requests[-1].url.params)
    assert params == {"limit": "50", "maturity": "hot", "q": "mcp"}


def test_redirect_is_not_followed():
    fake = FakeRadar(
        {"/v1/health": httpx.Response(302, headers={"location": "https://example.com/"})}
    )
    result = fake.client().health()
    assert result.state == "incompatible"
    assert "HTTP 302" in (result.detail or "")
    assert {r.url.host for r in fake.requests} == {"127.0.0.1"}


def test_radar_down_is_unavailable():
    result = FakeRadar(raises=httpx.ConnectError("refused")).client().list_tools()
    assert result.state == "unavailable"
    assert "ConnectError" in (result.detail or "")
    assert "127.0.0.1:8730" in (result.detail or "")


def test_radar_timeout_is_unavailable():
    result = FakeRadar(raises=httpx.ReadTimeout("slow")).client().changes_since(SINCE)
    assert result.state == "unavailable"


def test_broken_content_encoding_is_unavailable():
    bad_gzip = httpx.Response(
        200, stream=httpx.ByteStream(b"not gzip"), headers={"content-encoding": "gzip"}
    )
    result = FakeRadar({"/v1/health": bad_gzip}).client().health()
    assert result.state == "unavailable"


def test_5xx_is_unavailable():
    body = json_response({"error": "store error: OperationalError"}, 503)
    result = FakeRadar({"/v1/health": body}).client().health()
    assert result.state == "unavailable"
    assert "HTTP 503" in (result.detail or "")


def test_200_non_json_is_unavailable():
    result = (
        FakeRadar({"/v1/health": httpx.Response(200, text="not json at all")}).client().health()
    )
    assert result.state == "unavailable"
    assert "non-JSON" in (result.detail or "")


@pytest.mark.parametrize("status", [400, 403, 404, 422])
def test_other_4xx_is_incompatible_status_before_body(status):
    result = (
        FakeRadar({"/v1/health": httpx.Response(status, text="Invalid host header")})
        .client()
        .health()
    )
    assert result.state == "incompatible"
    assert f"HTTP {status}" in (result.detail or "")


def test_tools_400_without_cursor_is_incompatible():
    fake = FakeRadar({"/v1/tools": json_response({"error": "bad maturity"}, 400)})
    result = fake.client().list_tools(maturity="hot")
    assert result.state == "incompatible"
    assert "HTTP 400" in (result.detail or "")


def test_tools_400_with_cursor_is_bad_cursor():
    fake = FakeRadar({"/v1/tools": json_response({"error": "bad cursor 'zz'"}, 400)})
    result = fake.client().list_tools(cursor="zz")
    assert result.state == "bad_cursor"
    assert result.detail == "bad cursor 'zz'"


def test_unknown_slug_is_ok_without_data():
    fake = FakeRadar({"/v1/tools/nope": json_response({"error": "no tool 'nope'"}, 404)})
    result = fake.client().tool("nope")
    assert (result.state, result.data, result.detail) == ("ok", None, "no radar tool 'nope'")


def test_newer_schema_version_is_ok_and_logged_once(caplog):
    c = FakeRadar({"/v1/health": health(schema_version=2)}).client()
    with caplog.at_level(logging.INFO, logger="secondbrain.radar.client"):
        assert c.health().state == "ok"
        assert c.health().state == "ok"
    assert [r.levelno for r in caplog.records if "schema_version 2" in r.getMessage()] == [
        logging.INFO
    ]


def test_older_schema_version_is_incompatible():
    result = FakeRadar({"/v1/health": health(schema_version=0)}).client().health()
    assert result.state == "incompatible"
    assert "schema_version 0" in (result.detail or "")


def test_missing_required_field_is_incompatible():
    broken = tool()
    del broken["slug"]
    result = (
        FakeRadar({"/v1/tools": {"tools": [broken], "next_cursor": None}}).client().list_tools()
    )
    assert result.state == "incompatible"
    assert "slug" in (result.detail or "")


def test_unknown_enum_value_is_incompatible():
    fake = FakeRadar({"/v1/tools": {"tools": [tool(maturity="lukewarm")], "next_cursor": None}})
    result = fake.client().list_tools()
    assert result.state == "incompatible"
    assert "maturity" in (result.detail or "")


def test_additive_field_is_ignored():
    fake = FakeRadar({"/v1/tools": {"tools": [tool(tags=["solo"])], "next_cursor": None}})
    assert fake.client().list_tools().state == "ok"


def test_disabled_makes_no_network_call():
    fake = FakeRadar()
    c = fake.client(enabled=False)
    results = [c.list_tools(), c.tool("orca"), c.changes_since(SINCE), c.health()]
    assert [r.state for r in results] == ["disabled"] * 4
    assert fake.requests == []


def test_timeouts_per_purpose():
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    page = RadarClient.for_page(settings)._http.timeout
    brief = RadarClient.for_brief(settings)._http.timeout
    assert (page.read, page.connect) == (3.0, 1.0)
    assert (brief.connect, brief.read, brief.write, brief.pool) == (1.5, 1.5, 1.5, 1.5)


def test_client_closes_its_pool():
    with FakeRadar().client() as c:
        c.health()
    assert c._http.is_closed


def test_unicode_slug_is_quoted():
    fake = FakeRadar({"/v1/tools/café": detail("café")})
    fake.client().tool("café")
    assert fake.requests[-1].url.raw_path == b"/v1/tools/caf%C3%A9"


def test_changes_since_is_whole_utc_seconds():
    fake = FakeRadar()
    fake.client().changes_since(datetime(2026, 11, 29, 14, 30, 0, 500000, tzinfo=UTC))
    assert fake.requests[-1].url.params["since"] == "2026-11-29T14:30:00Z"


# --- the status × body matrix: every cell maps exactly per the Design §4 table ---------------

STATUSES = [
    100,
    101,
    200,
    204,
    301,
    302,
    304,
    400,
    403,
    404,
    409,
    422,
    429,
    500,
    502,
    503,
    504,
    599,
]
BODIES = ["valid", "{}", "[]", "not json", "", "bad-utf8"]
METHODS = {
    "health": ("/v1/health", health(), lambda c: c.health()),
    "list_tools": ("/v1/tools", {"tools": [tool()], "next_cursor": None}, lambda c: c.list_tools()),
    "tool": ("/v1/tools/orca", detail(), lambda c: c.tool("orca")),
    "changes_since": ("/v1/changes", changes(), lambda c: c.changes_since(SINCE)),
}


def _body(kind: str, valid: object) -> bytes:
    import json

    return {
        "valid": json.dumps(valid).encode(),
        "{}": b"{}",
        "[]": b"[]",
        "not json": b"not json",
        "": b"",
        "bad-utf8": b"\xff\xfe\xfa",
    }[kind]


def _expected(status: int, body: str, _method: str) -> str:
    if status >= 500:
        return "unavailable"
    if status < 200 or 300 <= status < 400:
        return "incompatible"
    if status >= 400:
        return "incompatible"  # a 404 is "no tool" only with Radar's own JSON error (tested separately)
    if body in ("not json", "", "bad-utf8"):
        return "unavailable"
    return "ok" if body == "valid" else "incompatible"


@pytest.mark.parametrize("method", list(METHODS))
@pytest.mark.parametrize("body", BODIES)
@pytest.mark.parametrize("status", STATUSES)
def test_client_status_body_matrix_maps_per_table(status, body, method):
    path, valid, call = METHODS[method]
    response = httpx.Response(status, content=_body(body, valid))
    result = call(FakeRadar({path: response}).client())
    assert result.state == _expected(status, body, method)


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ConnectError("x"),
        httpx.ReadTimeout("x"),
        httpx.RemoteProtocolError("x"),
        httpx.ReadError("x"),
        httpx.DecodingError("x"),
        httpx.TooManyRedirects("x"),
    ],
)
@pytest.mark.parametrize("method", list(METHODS))
def test_client_request_errors_are_unavailable(exc, method):
    _, _, call = METHODS[method]
    assert call(FakeRadar(raises=exc).client()).state == "unavailable"


# --- spec 012: set_call and sort ---------------------------------------------------------------------


def test_set_call_posts_json_without_browser_headers():
    fake = FakeRadar({"/v1/tools/orca/call": json_response(tool(my_call="trial"))})
    result = fake.client().set_call("orca", "trial", "try it")
    assert (result.state, result.data.my_call if result.data else None) == ("ok", "trial")
    sent = fake.requests[-1]
    assert sent.method == "POST" and sent.url.raw_path == b"/v1/tools/orca/call"
    assert json.loads(sent.content) == {"status": "trial", "note": "try it"}
    assert sent.headers["content-type"] == "application/json"
    assert "origin" not in sent.headers and "sec-fetch-site" not in sent.headers


def test_set_call_unknown_tool_is_ok_without_data():
    fake = FakeRadar({"/v1/tools/nope/call": json_response({"error": "no tool 'nope'"}, 404)})
    result = fake.client().set_call("nope", "trial")
    assert (result.state, result.data, result.detail) == ("ok", None, "no radar tool 'nope'")


def test_a_bare_404_from_an_older_radar_is_incompatible():
    result = FakeRadar().client().set_call("orca", "trial")  # unrouted: plain-text "Not Found"
    assert result.state == "incompatible" and "HTTP 404" in (result.detail or "")


@pytest.mark.parametrize("status", [400, 403, 413, 415])
def test_set_call_refusals_are_incompatible(status):
    fake = FakeRadar({"/v1/tools/orca/call": json_response({"error": "refused"}, status)})
    result = fake.client().set_call("orca", "trial")
    assert result.state == "incompatible" and f"HTTP {status}" in (result.detail or "")


def test_list_tools_forwards_sort():
    fake = FakeRadar()
    fake.client().list_tools(sort="signal")
    assert fake.requests[-1].url.params["sort"] == "signal"
