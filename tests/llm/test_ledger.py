from concurrent.futures import ThreadPoolExecutor

import pytest

from src.llm.client import LLMUsage
from src.llm.ledger import CostLedger


def _usage(stage="classify", cost=0.01, succeeded=True, **overrides) -> LLMUsage:
    data = {
        "stage": stage, "item_key": "1A", "model": "openai/gpt-5.4-mini", "provider": "OpenAI",
        "input_tokens": 1000, "output_tokens": 200, "reasoning_tokens": 50, "cached_tokens": 0,
        "cost_usd": cost, "latency_ms": 900.0, "succeeded": succeeded,
    }
    data.update(overrides)
    return LLMUsage(**data)


def test_totals_and_by_stage():
    ledger = CostLedger()
    ledger(_usage("classify", 0.01))
    ledger(_usage("classify", 0.02))
    ledger(_usage("verify", 0.005))

    totals = ledger.totals()
    assert totals.calls == 3
    assert totals.cost_usd == pytest.approx(0.035)
    assert totals.input_tokens == 3000
    assert totals.output_tokens == 600
    assert totals.reasoning_tokens == 150

    by_stage = ledger.by_stage()
    assert set(by_stage) == {"classify", "verify"}
    assert by_stage["classify"].calls == 2
    assert by_stage["classify"].cost_usd == pytest.approx(0.03)
    assert by_stage["verify"].cost_usd == pytest.approx(0.005)


def test_failed_and_unpriced_calls_are_counted_not_hidden():
    ledger = CostLedger()
    ledger(_usage(cost=0.01))
    ledger(_usage(cost=None, succeeded=False, input_tokens=None, output_tokens=None,
                  reasoning_tokens=None, error="APIStatusError:402"))
    ledger(_usage(cost=None))  # succeeded, but provider didn't report a cost

    totals = ledger.totals()
    assert totals.calls == 3
    assert totals.failed_calls == 1
    # A missing cost is reported as such, never silently treated as $0.
    assert totals.unpriced_calls == 2
    assert totals.cost_usd == pytest.approx(0.01)
    assert totals.input_tokens == 2000


def test_empty_ledger():
    totals = CostLedger().totals()
    assert (totals.calls, totals.cost_usd, totals.failed_calls) == (0, 0.0, 0)


def test_forwards_each_record_to_persist_sink():
    persisted = []
    ledger = CostLedger(persist=persisted.append)

    ledger(_usage())

    assert persisted == ledger.records


def test_is_safe_to_call_from_worker_threads():
    # The graph fans classify/verify calls out over a thread pool.
    ledger = CostLedger()
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: ledger(_usage(cost=0.001)), range(400)))

    assert ledger.totals().calls == 400
    assert ledger.totals().cost_usd == pytest.approx(0.4)
