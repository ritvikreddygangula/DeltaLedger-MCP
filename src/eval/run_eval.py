"""Runs the full align+classify+verify pipeline against the golden set and
produces EVAL_REPORT.md. Makes real, billed calls: classify + verify for
every alignment in every case through OpenRouter, embeddings and the Ragas
judge through OpenAI. Not part of the default test suite. The report
includes the exact OpenRouter cost of the classify/verify calls. tests/eval/test_golden_set_eval.py wraps this same logic as a
CI-marked test with a threshold-based pass/fail.

Usage: uv run python -m src.eval.run_eval
"""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv

from ..agents.graph import build_graph
from ..agents.verifier import VerifiedFinding
from ..llm.ledger import CostLedger, CostSummary
from ..storage.db import get_connection, init_db
from ..storage.llm_ledger import make_postgres_sink
from .baselines import always_flag, flag_by_diff_size, score_baseline
from .golden_set import GoldenSetCase, load_golden_set
from .scoring import EvalReport, SectionScore, aggregate_scores, score_case

if TYPE_CHECKING:
    # Only for the type hint below -- ragas_scoring pulls in the "eval" uv
    # dependency group (ragas itself), not installed by default. See the
    # local import inside run_eval() for why this can't be a normal
    # top-level import.
    from .ragas_scoring import RagasReport

GOLDEN_SET_DIR = Path(__file__).resolve().parent.parent.parent / "tests/fixtures/eval_golden_set"
REPORT_PATH = Path(__file__).resolve().parent.parent.parent / "EVAL_REPORT.md"

# Each case already runs its own alignments/findings concurrently (up to
# graph.MAX_WORKERS each). Running a few cases concurrently too -- rather
# than one full company at a time -- is what actually cuts wall-clock time
# for the whole golden set, not just within one company. Kept modest (not
# one worker per case) since each case can itself burst up to 8 requests;
# retry logic in src/llm/client.py absorbs the added rate-limit risk.
CASE_MAX_WORKERS = 3

KNOWN_LIMITATIONS = """## Known limitations

- **Golden set size**: 6 filing pairs (24 section-level judgments), smaller than the
  spec's suggested 15-25. Building and verifying each pair well (reading the real
  diff, confirming a genuine event, drafting ground truth) is real labor; a smaller
  honestly-labeled set was chosen over a larger rushed one. Precision/recall/
  calibration numbers here should be read as directional, not statistically
  rigorous, until the set is expanded.
- **Category matching is out of scope for v1**: scoring is binary at the section
  level ("was a material change correctly flagged for this section, yes or no"),
  not an exact match on the classifier's category label (e.g. `new_litigation` vs
  `substantive_change`). Reasonable category disagreements between the ground
  truth and the classifier are not counted as errors.
- **LLM output is not fully deterministic**: re-running this eval will produce
  slightly different findings, tiers, and confidence scores each time, even
  against identical input text. Scores here are a single run's snapshot, not a
  fixed constant.
- **Two candidate filing pairs were dropped during curation, not silently
  avoided, because they exposed real pipeline limitations**:
  - Wells Fargo (WFC): all four target sections incorporate their actual content
    by reference to a separate "Annual Report to Shareholders" exhibit that the
    EDGAR connector does not fetch. The pipeline currently cannot evaluate filers
    that structure their 10-K this way.
  - Costco (COST): the section parser selected the wrong "Item 8" boundary for
    this filing's structure, capturing the Exhibits list instead of the real
    financial statements. A parsing edge case, not a materiality-judgment issue.
"""


@contextmanager
def _case_ledger(run_id: str | None, run_label: str):
    """An in-memory CostLedger that, when DATABASE_URL is set, also writes
    every call to the llm_calls table. Each case gets its own connection,
    since cases run concurrently. The schema must already exist: see
    run_eval(), which creates it once up front."""
    if run_id is None or not os.environ.get("DATABASE_URL"):
        yield CostLedger()
        return
    with get_connection() as conn:
        yield CostLedger(persist=make_postgres_sink(conn, run_id=run_id, run_label=run_label))


def run_case(
    case: GoldenSetCase, run_id: str | None = None,
) -> tuple[list[SectionScore], list[VerifiedFinding], CostSummary]:
    # No LLM cache here on purpose: every eval run measures the model as it
    # is today, and its cost, rather than replaying earlier answers.
    with _case_ledger(run_id, f"eval:{case.ticker}") as ledger:
        graph = build_graph(on_usage=ledger)
        result = graph.invoke(
            {
                "older_sections": case.older_filing["sections"],
                "newer_sections": case.newer_filing["sections"],
            }
        )
    verified_findings = result["verified_findings"]
    return score_case(case.ground_truth, verified_findings), verified_findings, ledger.totals()


BASELINES = {
    "always_flag": always_flag,
    "diff_size": flag_by_diff_size,
}


def run_baseline_eval(golden_set_dir: Path = GOLDEN_SET_DIR) -> dict[str, EvalReport]:
    """Scores the mechanical, no-LLM baselines against the real golden set.
    Makes zero LLM calls -- unlike run_eval() below, safe to run in the
    default `uv run pytest` job on every push, not just manually. See
    docs/BASELINE_EVAL_SPEC.md.
    """
    cases = load_golden_set(golden_set_dir)
    return {
        name: aggregate_scores(
            [score for case in cases for score in score_baseline(case.ground_truth, predict(case))]
        )
        for name, predict in BASELINES.items()
    }


def run_eval(
    golden_set_dir: Path = GOLDEN_SET_DIR,
) -> tuple[
    EvalReport,
    list[tuple[GoldenSetCase, list[SectionScore]]],
    RagasReport,
    dict[str, EvalReport],
    list[tuple[GoldenSetCase, CostSummary]],
]:
    # Local, not top-level -- see the TYPE_CHECKING import above.
    from .ragas_scoring import build_ragas_samples, score_with_ragas

    load_dotenv()  # pytest doesn't load .env automatically the way our scripts do
    cases = load_golden_set(golden_set_dir)
    if os.environ.get("DATABASE_URL"):
        # Once, before the cases fan out: concurrent CREATE TABLE IF NOT
        # EXISTS from several connections deadlocks in Postgres.
        with get_connection() as conn:
            init_db(conn)
    with ThreadPoolExecutor(max_workers=CASE_MAX_WORKERS) as executor:
        # executor.map preserves input order in its output regardless of
        # which case finishes first, so zip(cases, ...) still pairs each
        # case with its own results correctly.
        # One run id for the whole eval, so its rows group together in
        # llm_calls (one row per case via the eval:<TICKER> label).
        results = list(executor.map(partial(run_case, run_id=uuid.uuid4().hex), cases))
    case_scores = [(case, scores) for case, (scores, _, _) in zip(cases, results)]
    case_costs = [(case, cost) for case, (_, _, cost) in zip(cases, results)]
    all_scores = [score for _, scores in case_scores for score in scores]
    report = aggregate_scores(all_scores)

    # Same findings already produced above, not a second pipeline run --
    # scoring faithfulness/answer-correctness against a re-run would compare
    # against different (LLM output isn't fully deterministic) findings than
    # what precision/recall was just computed from.
    ragas_samples = [
        sample
        for case, (_, verified_findings, _) in zip(cases, results)
        for sample in build_ragas_samples(case, verified_findings)
    ]
    ragas_report: RagasReport = score_with_ragas(ragas_samples)

    # No dependency on the pipeline run above -- reuses the free function so
    # there's one definition of "what the baselines are," not two.
    baseline_reports = run_baseline_eval(golden_set_dir)

    return report, case_scores, ragas_report, baseline_reports, case_costs


def _pct(value: float | None) -> str:
    return f"{value:.0%}" if value is not None else "N/A"


def _confidence(value: float | None) -> str:
    return f"{value:.2f}" if value is not None else "N/A"


def _cost_section(case_costs: list[tuple[GoldenSetCase, CostSummary]]) -> list[str]:
    lines = [
        "## Cost",
        "",
        "| Case | Calls | Input tokens | Output tokens | Cost |",
        "|---|---|---|---|---|",
    ]
    for case, c in case_costs:
        lines.append(
            f"| {case.ticker} | {c.calls} | {c.input_tokens:,} | {c.output_tokens:,} | ${c.cost_usd:.4f} |"
        )
    total_cost = sum(c.cost_usd for _, c in case_costs)
    total_calls = sum(c.calls for _, c in case_costs)
    unpriced = sum(c.unpriced_calls for _, c in case_costs)
    lines += [
        f"| **Total** | {total_calls} | | | **${total_cost:.4f}** |",
        "",
        f"Average per filing pair: ${total_cost / len(case_costs):.4f}. Classify and verify"
        " calls only, as reported by OpenRouter; embeddings and the Ragas judge are not"
        " included.",
    ]
    if unpriced:
        lines.append(f"{unpriced} call(s) reported no cost (failed calls), so the total is a lower bound.")
    lines.append("")
    return lines


def _note_for(case: GoldenSetCase, item_key: str) -> str:
    entry = next((g for g in case.ground_truth if g.item_key == item_key), None)
    return entry.note if entry else ""


def format_report(
    report: EvalReport,
    case_scores: list[tuple[GoldenSetCase, list[SectionScore]]],
    ragas_report: RagasReport,
    baseline_reports: dict[str, EvalReport],
    case_costs: list[tuple[GoldenSetCase, CostSummary]] | None = None,
) -> str:
    total = report.tp + report.fp + report.fn + report.tn
    lines = [
        "# Eval Report",
        "",
        f"Golden set: {len(case_scores)} filing pairs, {total} section-level judgments.",
        "",
        "## Scores",
        "",
        f"- Precision: {_pct(report.precision)} ({report.tp} TP / {report.tp + report.fp} claimed)",
        f"- Recall: {_pct(report.recall)} ({report.tp} TP / {report.tp + report.fn} expected)",
        f"- TP={report.tp}  FP={report.fp}  FN={report.fn}  TN={report.tn}",
        "",
        "## Baseline comparison",
        "",
        "| | Precision | Recall |",
        "|---|---|---|",
        f"| Pipeline | {_pct(report.precision)} | {_pct(report.recall)} |",
    ]
    for name, baseline_report in baseline_reports.items():
        lines.append(f"| {name} | {_pct(baseline_report.precision)} | {_pct(baseline_report.recall)} |")
    lines += [
        "",
        "(`always_flag` predicts every evaluable section is material -- the floor."
        " `diff_size` predicts material only if the section's diff exceeds a size"
        " threshold, no model call either. Neither costs anything to re-run. See"
        " docs/BASELINE_EVAL_SPEC.md.)",
        "",
        "## Confidence calibration",
        "",
        f"- Avg confidence, true positives: {_confidence(report.avg_confidence_tp)}",
        f"- Avg confidence, false positives: {_confidence(report.avg_confidence_fp)}",
        "",
        "(True positives should score meaningfully higher than false positives on"
        " average -- that's what makes 'confidence' a real signal rather than a"
        " number an LLM made up.)",
        "",
        "## Ragas scores",
        "",
        f"- Faithfulness: {_pct(ragas_report.faithfulness)}",
        f"- Answer correctness: {_pct(ragas_report.answer_correctness)}",
        f"- Scored over {ragas_report.n_samples} finding(s) (the TP cases above -- "
        "sections with an expected, credible finding to score)",
        "",
        "(Faithfulness checks whether a finding's reasoning is actually grounded in"
        " the diffed section text the classifier saw, independent of and at finer"
        " grain than the Verifier's own verbatim-excerpt check. Answer correctness"
        " compares that reasoning against this golden set's hand-written ground-truth"
        " note. See docs/RAGAS_EVAL_SPEC.md.)",
        "",
    ]
    if case_costs:
        lines += _cost_section(case_costs)
    lines += [
        "## Per-case results",
        "",
    ]
    for case, scores in case_scores:
        lines.append(f"### {case.ticker}")
        for s in scores:
            conf = f" (confidence={s.confidence:.2f})" if s.confidence is not None else ""
            lines.append(f"- Item {s.item_key}: {s.outcome.upper()}{conf}")
        lines.append("")

    lines.append("## False positives")
    lines.append("")
    false_positives = [(case, s) for case, scores in case_scores for s in scores if s.outcome == "fp"]
    if not false_positives:
        lines.append("None.")
    for case, s in false_positives:
        lines.append(
            f"- **{case.ticker} Item {s.item_key}** (confidence={s.confidence:.2f}): "
            f"ground truth expected no finding -- {_note_for(case, s.item_key)}"
        )
    lines.append("")

    lines.append("## False negatives")
    lines.append("")
    false_negatives = [(case, s) for case, scores in case_scores for s in scores if s.outcome == "fn"]
    if not false_negatives:
        lines.append("None.")
    for case, s in false_negatives:
        lines.append(
            f"- **{case.ticker} Item {s.item_key}**: ground truth expected a finding "
            f"but the pipeline produced none credible -- {_note_for(case, s.item_key)}"
        )
    lines.append("")

    lines.append(KNOWN_LIMITATIONS)
    return "\n".join(lines)


def main() -> None:
    report, case_scores, ragas_report, baseline_reports, case_costs = run_eval()
    REPORT_PATH.write_text(
        format_report(report, case_scores, ragas_report, baseline_reports, case_costs),
        encoding="utf-8",
    )
    total_cost = sum(c.cost_usd for _, c in case_costs)
    print(f"Classify+verify cost: ${total_cost:.4f} across {len(case_costs)} filing pairs")
    print(f"Precision: {_pct(report.precision)}  Recall: {_pct(report.recall)}")
    print(f"TP={report.tp} FP={report.fp} FN={report.fn} TN={report.tn}")
    print(f"Avg confidence TP={_confidence(report.avg_confidence_tp)} FP={_confidence(report.avg_confidence_fp)}")
    print(
        f"Ragas faithfulness={_pct(ragas_report.faithfulness)} "
        f"answer_correctness={_pct(ragas_report.answer_correctness)} "
        f"(n={ragas_report.n_samples})"
    )
    for name, baseline_report in baseline_reports.items():
        print(
            f"Baseline {name}: precision={_pct(baseline_report.precision)} "
            f"recall={_pct(baseline_report.recall)}"
        )
    print(f"Report written to {REPORT_PATH}")


if __name__ == "__main__":
    main()
