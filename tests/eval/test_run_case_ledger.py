"""run_case's cost recording, with the graph faked out: no LLM calls."""

import os

import src.eval.run_eval as run_eval_module
from src.eval.golden_set import GoldenSetCase
from src.llm.client import LLMUsage


def _case() -> GoldenSetCase:
    return GoldenSetCase(
        ticker="TEST",
        older_filing={"accession_number": "old", "filing_date": "2024-01-01", "sections": []},
        newer_filing={"accession_number": "new", "filing_date": "2025-01-01", "sections": []},
        ground_truth=[],
    )


def _fake_build_graph(on_usage):
    class _Graph:
        def invoke(self, state):
            on_usage(LLMUsage(
                stage="classify", item_key="1A", model="m", provider="p",
                input_tokens=10, output_tokens=5, reasoning_tokens=0, cached_tokens=0,
                cost_usd=0.002, latency_ms=1.0, succeeded=True,
            ))
            return {"verified_findings": []}

    return _Graph()


def test_run_case_records_costs_to_postgres_when_database_url_set(pg_conn, monkeypatch):
    monkeypatch.setattr(run_eval_module, "build_graph", _fake_build_graph)
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])

    _, _, cost = run_eval_module.run_case(_case(), run_id="eval-run-1")

    assert cost.calls == 1
    rows = pg_conn.execute("SELECT run_id, run_label, cost_usd FROM llm_calls").fetchall()
    assert [(r["run_id"], r["run_label"], float(r["cost_usd"])) for r in rows] == [
        ("eval-run-1", "eval:TEST", 0.002)
    ]


def test_run_case_stays_in_memory_without_database_url(monkeypatch):
    monkeypatch.setattr(run_eval_module, "build_graph", _fake_build_graph)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    _, _, cost = run_eval_module.run_case(_case(), run_id="eval-run-1")

    assert cost.calls == 1
    assert cost.cost_usd == 0.002
