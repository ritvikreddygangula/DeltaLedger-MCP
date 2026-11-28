from decimal import Decimal

import pytest

from src.llm.client import LLMUsage
from src.storage.llm_ledger import make_postgres_sink, run_summaries, stage_costs


def _usage(stage="classify", cost=0.01, succeeded=True, **overrides) -> LLMUsage:
    data = {
        "stage": stage, "item_key": "1A", "model": "openai/gpt-5.4-mini", "provider": "OpenAI",
        "input_tokens": 1000, "output_tokens": 200, "reasoning_tokens": 50, "cached_tokens": 0,
        "cost_usd": cost, "latency_ms": 900.0, "succeeded": succeeded, "generation_id": "gen-1",
    }
    data.update(overrides)
    return LLMUsage(**data)


def test_sink_persists_every_field(pg_conn):
    sink = make_postgres_sink(pg_conn, run_id="run-1", run_label="AAPL")

    sink(_usage(error=None))

    row = pg_conn.execute("SELECT * FROM llm_calls").fetchone()
    assert row["run_id"] == "run-1"
    assert row["run_label"] == "AAPL"
    assert (row["stage"], row["item_key"], row["model"], row["provider"]) == (
        "classify", "1A", "openai/gpt-5.4-mini", "OpenAI",
    )
    assert (row["input_tokens"], row["output_tokens"], row["reasoning_tokens"]) == (1000, 200, 50)
    # NUMERIC, not float: summing thousands of sub-cent costs must not drift.
    assert row["cost_usd"] == Decimal("0.01")
    assert row["succeeded"] is True
    assert row["generation_id"] == "gen-1"
    assert row["created_at"] is not None


def test_sink_persists_failed_call_with_null_cost(pg_conn):
    sink = make_postgres_sink(pg_conn, run_id="run-1", run_label="AAPL")

    sink(_usage(cost=None, succeeded=False, input_tokens=None, output_tokens=None,
                reasoning_tokens=None, error="APIStatusError:402"))

    row = pg_conn.execute("SELECT cost_usd, succeeded, error FROM llm_calls").fetchone()
    assert row == {"cost_usd": None, "succeeded": False, "error": "APIStatusError:402"}


def test_run_summaries_newest_first_with_totals(pg_conn):
    first = make_postgres_sink(pg_conn, run_id="run-1", run_label="AAPL")
    first(_usage("classify", 0.01))
    first(_usage("verify", 0.02))
    pg_conn.execute("UPDATE llm_calls SET created_at = now() - interval '1 hour'")
    pg_conn.commit()
    second = make_postgres_sink(pg_conn, run_id="run-2", run_label="MSFT")
    second(_usage("classify", 0.5))
    second(_usage("classify", None, succeeded=False))

    runs = run_summaries(pg_conn, limit=10)

    assert [r["run_id"] for r in runs] == ["run-2", "run-1"]
    assert runs[0]["run_label"] == "MSFT"
    assert runs[0]["calls"] == 2
    assert runs[0]["failed_calls"] == 1
    assert runs[0]["cost_usd"] == Decimal("0.5")
    assert runs[1]["cost_usd"] == Decimal("0.03")


def test_stage_costs_for_one_run(pg_conn):
    sink = make_postgres_sink(pg_conn, run_id="run-1", run_label="AAPL")
    sink(_usage("classify", 0.01, item_key="1A"))
    sink(_usage("classify", 0.03, item_key="7"))
    sink(_usage("verify", 0.02, item_key="7"))

    rows = stage_costs(pg_conn, "run-1")

    assert [(r["stage"], r["item_key"], r["calls"], r["cost_usd"]) for r in rows] == [
        ("classify", "7", 1, Decimal("0.03")),
        ("verify", "7", 1, Decimal("0.02")),
        ("classify", "1A", 1, Decimal("0.01")),
    ]


def test_llm_calls_has_rls_enabled(pg_conn):
    row = pg_conn.execute(
        "SELECT relrowsecurity FROM pg_class WHERE relname = 'llm_calls' AND relkind = 'r'"
    ).fetchone()
    assert row is not None and row["relrowsecurity"] is True


@pytest.mark.parametrize("bad", ["", None])
def test_sink_requires_a_run_id(pg_conn, bad):
    with pytest.raises(ValueError):
        make_postgres_sink(pg_conn, run_id=bad, run_label="AAPL")
