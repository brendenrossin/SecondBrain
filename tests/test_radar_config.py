"""Spec 010 — Radar origin setting (config.py) and test-env isolation."""

import pytest
from pydantic import ValidationError

from secondbrain.config import Settings


@pytest.fixture
def no_env_file(monkeypatch):
    for name in ("SECONDBRAIN_RADAR_ENABLED", "SECONDBRAIN_RADAR_ORIGIN"):
        monkeypatch.delenv(name, raising=False)


def _settings(**env: str) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[call-arg]


@pytest.mark.usefixtures("no_env_file")
def test_default_origin_is_loopback_and_radar_off():
    s = _settings()
    assert s.radar_origin == "http://127.0.0.1:8730"
    assert s.radar_enabled is False


@pytest.mark.parametrize(
    ("origin", "stored"),
    [
        ("http://localhost:8730", "http://localhost:8730"),
        ("HTTP://LOCALHOST:8730", "http://localhost:8730"),
        ("http://127.0.0.1:8730/", "http://127.0.0.1:8730"),
    ],
)
def test_loopback_origins_are_accepted_and_normalised(monkeypatch, origin, stored):
    monkeypatch.setenv("SECONDBRAIN_RADAR_ORIGIN", origin)
    assert _settings().radar_origin == stored


@pytest.mark.parametrize(
    "origin",
    [
        "http://radar.example.com:8730",
        "http://127.0.0.1@evil.com:8730",
        "http://127.0.0.1.evil.com:8730",
        "http://localhost.evil.com:8730",
        "ftp://127.0.0.1:8730",
        "https://127.0.0.1:8730",
        "http://[::1]:8730",
        "http://:8730",
        "http://127.0.0.1:99999",
    ],
)
def test_non_loopback_and_lookalike_origins_are_refused(monkeypatch, origin):
    monkeypatch.setenv("SECONDBRAIN_RADAR_ORIGIN", origin)
    with pytest.raises(ValidationError, match="radar_origin must be a loopback"):
        _settings()


@pytest.mark.parametrize(
    "origin",
    ["http://127.0.0.1:8730/v1", "http://127.0.0.1:8730?x=1", "http://127.0.0.1:8730#f"],
)
def test_origin_with_path_query_or_fragment_is_refused(monkeypatch, origin):
    monkeypatch.setenv("SECONDBRAIN_RADAR_ORIGIN", origin)
    with pytest.raises(ValidationError, match="radar_origin must not have a path"):
        _settings()


def test_radar_disabled_under_test_env(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("SECONDBRAIN_RADAR_ENABLED=true\n")
    assert Settings(_env_file=env_file).radar_enabled is False  # type: ignore[call-arg]
