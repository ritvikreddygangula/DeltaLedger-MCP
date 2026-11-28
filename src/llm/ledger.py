"""Collects the LLMUsage record of every chat call in one run and totals it.

A CostLedger is itself a UsageSink, so it plugs straight into
classify_alignment / verify_findings_for_alignment (via build_graph's
on_usage). It keeps records in memory for the end-of-run summary and can
also forward each one to a persistent sink, such as the Postgres llm_calls
table (see src/storage/llm_ledger.py).
"""

from __future__ import annotations

import threading
from collections import defaultdict
from dataclasses import dataclass

from .client import LLMUsage, UsageSink


@dataclass(frozen=True)
class CostSummary:
    calls: int
    failed_calls: int
    # Calls whose cost wasn't reported (failures, or a provider that omits
    # it). Shown next to cost_usd so a partial total is never mistaken for
    # a complete one.
    unpriced_calls: int
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cost_usd: float


def summarize(records: list[LLMUsage]) -> CostSummary:
    return CostSummary(
        calls=len(records),
        failed_calls=sum(1 for r in records if not r.succeeded),
        unpriced_calls=sum(1 for r in records if r.cost_usd is None),
        input_tokens=sum(r.input_tokens or 0 for r in records),
        output_tokens=sum(r.output_tokens or 0 for r in records),
        reasoning_tokens=sum(r.reasoning_tokens or 0 for r in records),
        cost_usd=sum(r.cost_usd or 0.0 for r in records),
    )


class CostLedger:
    def __init__(self, persist: UsageSink | None = None) -> None:
        self._persist = persist
        self._lock = threading.Lock()
        self.records: list[LLMUsage] = []

    def __call__(self, usage: LLMUsage) -> None:
        # Called from the graph's worker threads. The lock also serializes
        # writes to the persist sink, which may share one DB connection.
        with self._lock:
            self.records.append(usage)
            if self._persist is not None:
                self._persist(usage)

    def totals(self) -> CostSummary:
        with self._lock:
            return summarize(list(self.records))

    def by_stage(self) -> dict[str, CostSummary]:
        with self._lock:
            groups: dict[str, list[LLMUsage]] = defaultdict(list)
            for r in self.records:
                groups[r.stage].append(r)
        return {stage: summarize(rs) for stage, rs in sorted(groups.items())}


def format_summary(ledger: CostLedger) -> str:
    """A few human-readable lines for the end of a script run."""
    lines = []
    for stage, s in [("total", ledger.totals()), *ledger.by_stage().items()]:
        line = (
            f"  {stage:<9} {s.calls:>3} call(s)  ${s.cost_usd:.4f}  "
            f"in={s.input_tokens:,} out={s.output_tokens:,} (reasoning {s.reasoning_tokens:,})"
        )
        if s.failed_calls:
            line += f"  failed={s.failed_calls}"
        if s.unpriced_calls:
            line += f"  unpriced={s.unpriced_calls}"
        lines.append(line)
    return "\n".join(lines)
