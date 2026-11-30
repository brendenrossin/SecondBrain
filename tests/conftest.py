"""Shared test fixtures."""

import os
from contextlib import contextmanager

# Before the app is imported: its TrustedHostMiddleware reads this once, and FastAPI's
# TestClient sends Host "testserver". Production never allows it.
os.environ.setdefault("SECONDBRAIN_TRUSTED_HOSTS", '["127.0.0.1", "localhost", "testserver"]')

import pytest
from fastapi.testclient import TestClient

from secondbrain.api.dependencies import get_settings
from secondbrain.main import app
from secondbrain.radar import line
from secondbrain.radar.client import RadarClient


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def _radar_off(monkeypatch):
    """Spec 010: no test ever reaches a live Radar, whatever the repo .env says.

    Forces SECONDBRAIN_RADAR_ENABLED=false, rebuilds the cached settings around each test, and
    makes the briefing's Radar client a disabled one. Radar tests re-patch what they need.
    """
    monkeypatch.setenv("SECONDBRAIN_RADAR_ENABLED", "false")
    get_settings.cache_clear()
    monkeypatch.setattr(line, "make_client", lambda s: RadarClient.for_brief(s, enabled=False))
    yield
    get_settings.cache_clear()


@contextmanager
def override_vault_path(path):
    """Temporarily override the cached settings vault_path, restoring it on exit."""
    settings = get_settings()
    original = settings.vault_path
    settings.vault_path = path
    try:
        yield settings
    finally:
        settings.vault_path = original


# --- Spec 001 recall fixture kit -------------------------------------------------


@pytest.fixture(scope="session")
def recall_index(tmp_path_factory):
    """Real stores over the committed fixture vault, built once per session (read-only)."""
    from tests.fixtures.recall.index import FIXTURE_VAULT, build_index

    return build_index(FIXTURE_VAULT, tmp_path_factory.mktemp("recall-index"))


@pytest.fixture
def recall_index_copy(recall_index, tmp_path):
    """A per-test copy of the session index for scenarios that write to stores."""
    from tests.fixtures.recall.index import copy_index

    return copy_index(recall_index, tmp_path / "recall-data")
