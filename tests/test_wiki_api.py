"""Tests for wiki API scoring logic and models."""

import asyncio
import logging
import sqlite3
from unittest.mock import MagicMock

import pytest

from secondbrain.api import wiki
from secondbrain.api.wiki import compute_wiki_suggestion
from secondbrain.ingestion.pipeline import IngestionJob, JobStatus
from tests.conftest import override_vault_path


class TestWikiSuggestionScoring:
    def test_eligible_answer(self) -> None:
        suggestion = compute_wiki_suggestion(
            "PASS", "A" * 300, ["Note A", "Note B", "Note C"], "How does X relate to Y?"
        )
        assert suggestion.eligible

    def test_ineligible_short_answer(self) -> None:
        suggestion = compute_wiki_suggestion(
            "PASS", "Yes.", ["Note A", "Note B", "Note C"], "Is X true?"
        )
        assert not suggestion.eligible

    def test_ineligible_no_results(self) -> None:
        suggestion = compute_wiki_suggestion("NO_RESULTS", "A" * 300, [], "What is X?")
        assert not suggestion.eligible

    def test_ineligible_factual_lookup(self) -> None:
        suggestion = compute_wiki_suggestion(
            "PASS", "A" * 300, ["Note A", "Note B", "Note C"], "When was the meeting?"
        )
        assert not suggestion.eligible

    def test_eligible_factual_lookup_with_long_answer(self) -> None:
        """A 'when' query with a long answer should still be eligible."""
        suggestion = compute_wiki_suggestion(
            "PASS", "A" * 600, ["Note A", "Note B", "Note C"], "When did this happen?"
        )
        assert suggestion.eligible

    def test_ineligible_where_query_short_answer(self) -> None:
        suggestion = compute_wiki_suggestion(
            "PASS", "A" * 300, ["Note A", "Note B", "Note C"], "Where is the office?"
        )
        assert not suggestion.eligible

    def test_ineligible_who_query_short_answer(self) -> None:
        suggestion = compute_wiki_suggestion(
            "PASS", "A" * 300, ["Note A", "Note B", "Note C"], "Who leads the team?"
        )
        assert not suggestion.eligible

    def test_ineligible_irrelevant_retrieval_label(self) -> None:
        suggestion = compute_wiki_suggestion(
            "IRRELEVANT", "A" * 300, ["Note A", "Note B", "Note C"], "How does X work?"
        )
        assert not suggestion.eligible

    def test_ineligible_hallucination_risk_label(self) -> None:
        suggestion = compute_wiki_suggestion(
            "HALLUCINATION_RISK", "A" * 300, ["Note A", "Note B", "Note C"], "How does X work?"
        )
        assert not suggestion.eligible

    def test_ineligible_too_few_citations(self) -> None:
        suggestion = compute_wiki_suggestion(
            "PASS", "A" * 300, ["Note A", "Note B"], "How does X work?"
        )
        assert not suggestion.eligible

    def test_deduplicates_citation_titles(self) -> None:
        """Duplicate citation titles count as one source."""
        suggestion = compute_wiki_suggestion(
            "PASS", "A" * 300, ["Note A", "Note A", "Note A"], "How does X work?"
        )
        assert not suggestion.eligible

    def test_eligible_reason_mentions_source_count(self) -> None:
        suggestion = compute_wiki_suggestion(
            "PASS",
            "A" * 300,
            ["Note A", "Note B", "Note C", "Note D"],
            "How does X relate to Y?",
        )
        assert suggestion.eligible
        assert "4" in suggestion.reason

    def test_ineligible_reason_is_set(self) -> None:
        suggestion = compute_wiki_suggestion("NO_RESULTS", "A" * 300, [], "What is X?")
        assert not suggestion.eligible
        assert suggestion.reason != ""

    def test_exactly_three_citations_eligible(self) -> None:
        """Exactly 3 unique citations should meet the minimum threshold."""
        suggestion = compute_wiki_suggestion(
            "PASS",
            "A" * 300,
            ["Note A", "Note B", "Note C"],
            "How does this framework work?",
        )
        assert suggestion.eligible

    def test_query_case_insensitive_factual_check(self) -> None:
        """Factual prefix check should be case-insensitive."""
        suggestion = compute_wiki_suggestion(
            "PASS", "A" * 300, ["Note A", "Note B", "Note C"], "WHEN was the meeting?"
        )
        assert not suggestion.eligible


# --- Spec 006: ingestion job callback ------------------------------------------------


@pytest.fixture
def stub_pipeline_deps(monkeypatch, tmp_path):
    """Build a pipeline without an Anthropic key or a real vault."""
    monkeypatch.setattr(wiki, "get_safety_auditor", lambda: MagicMock())
    monkeypatch.setattr(wiki, "get_wiki_compiler", lambda: MagicMock())
    monkeypatch.setattr(wiki, "get_vault_manifest", lambda: "")
    with override_vault_path(tmp_path):
        yield


def _stub_run(monkeypatch, run):
    monkeypatch.setattr(wiki.IngestionPipeline, "run", lambda _self, url: run(url))


async def _drain() -> None:
    """Await every task the job started (the _run task and its callback)."""
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    await asyncio.gather(*pending)


class TestIngestionJobCallback:
    @pytest.mark.usefixtures("stub_pipeline_deps")
    async def test_on_complete_receives_the_merged_job(self, monkeypatch):
        _stub_run(
            monkeypatch,
            lambda url: IngestionJob(
                job_id="inner", url=url, status=JobStatus.COMPLETE, result_path="/v/Wiki/x.md"
            ),
        )
        cb = MagicMock()
        job_id = wiki.start_ingestion_job("https://example.com/a", on_complete=cb)
        await _drain()
        cb.assert_called_once()
        job = cb.call_args.args[0]
        assert (job.job_id, job.status, job.result_path) == (
            job_id,
            JobStatus.COMPLETE,
            "/v/Wiki/x.md",
        )

    @pytest.mark.usefixtures("stub_pipeline_deps")
    async def test_the_running_task_is_strongly_held_until_done(self, monkeypatch):
        _stub_run(
            monkeypatch,
            lambda url: IngestionJob(job_id="inner", url=url, status=JobStatus.COMPLETE),
        )
        wiki.start_ingestion_job("https://example.com/a")
        assert len(wiki._background_tasks) == 1
        await _drain()
        assert wiki._background_tasks == set()

    @pytest.mark.usefixtures("stub_pipeline_deps")
    async def test_on_complete_runs_when_the_pipeline_raises(self, monkeypatch):
        def boom(_url):
            raise RuntimeError("boom")

        _stub_run(monkeypatch, boom)
        cb = MagicMock()
        wiki.start_ingestion_job("https://example.com/a", on_complete=cb)
        await _drain()
        cb.assert_called_once()
        job = cb.call_args.args[0]
        assert (job.status, job.error) == (JobStatus.FAILED, "boom")

    @pytest.mark.usefixtures("stub_pipeline_deps")
    async def test_a_failing_callback_does_not_break_the_job(self, monkeypatch, caplog):
        _stub_run(
            monkeypatch,
            lambda url: IngestionJob(job_id="i", url=url, status=JobStatus.COMPLETE),
        )

        def bad_cb(_job):
            raise sqlite3.OperationalError("database is locked")

        with caplog.at_level(logging.ERROR, logger="secondbrain.api.wiki"):
            job_id = wiki.start_ingestion_job("https://example.com/a", on_complete=bad_cb)
            await _drain()
        status = await wiki.wiki_ingest_status(job_id)
        assert status.status == "complete"
        assert any("callback" in r.getMessage() for r in caplog.records)

    def test_wiki_ingest_is_unaffected(self, client, monkeypatch):
        start = MagicMock(return_value="job123")
        monkeypatch.setattr(wiki, "start_ingestion_job", start)
        resp = client.post("/api/v1/wiki/ingest", json={"url": "https://example.com/a"})
        assert resp.status_code == 200
        assert resp.json()["job_id"] == "job123"
        start.assert_called_once()
        assert start.call_args.args == ("https://example.com/a",)
        assert start.call_args.kwargs.get("on_complete") is None
