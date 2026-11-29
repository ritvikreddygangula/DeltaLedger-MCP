from scripts.cost_report import format_runs, format_stages
from src.llm.client import LLMUsage
from src.storage.llm_ledger import make_postgres_sink, run_summaries, stage_costs


def _usage(stage, item_key, cost):
    return LLMUsage(
        stage=stage, item_key=item_key, model="openai/gpt-5.4-mini", provider="OpenAI",
        input_tokens=12000, output_tokens=800, reasoning_tokens=300, cached_tokens=0,
        cost_usd=cost, latency_ms=1500.0, succeeded=True,
    )


def test_reports_render_real_query_results(pg_conn):
    sink = make_postgres_sink(pg_conn, run_id="abc123", run_label="AAPL")
    sink(_usage("classify", "1A", 0.0123))
    sink(_usage("verify", "1A", 0.0045))

    runs = format_runs(run_summaries(pg_conn))
    stages = format_stages(stage_costs(pg_conn, "abc123"))

    assert "AAPL" in runs and "abc123" in runs and "$  0.0168" in runs
    assert stages.splitlines()[1].split()[:3] == ["classify", "1A", "1"]
    assert "12,000" in stages


def test_reports_handle_empty_results():
    assert "No LLM calls recorded" in format_runs([])
    assert "No calls recorded" in format_stages([])
