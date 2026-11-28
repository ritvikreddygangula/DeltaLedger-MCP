"""Shows where the LLM money went, from the llm_calls table. Read-only, and
makes no LLM calls.

Usage:
  uv run python -m scripts.cost_report             # recent runs, newest first
  uv run python -m scripts.cost_report <run_id>    # one run, by stage and section
"""

import sys
from datetime import timezone

from dotenv import load_dotenv

from src.storage.db import get_connection
from src.storage.llm_ledger import run_summaries, stage_costs


def format_runs(rows: list[dict]) -> str:
    if not rows:
        return "No LLM calls recorded yet. Run scripts/run_pipeline.py first."
    lines = [f"{'started (UTC)':<17} {'label':<8} {'calls':>5} {'failed':>6} {'cost':>9}  run_id"]
    for r in rows:
        lines.append(
            f"{r['started_at'].astimezone(timezone.utc):%Y-%m-%d %H:%M} {r['run_label']:<8} {r['calls']:>5} "
            f"{r['failed_calls']:>6} ${r['cost_usd']:>8.4f}  {r['run_id']}"
        )
    total = sum(r["cost_usd"] for r in rows)
    lines.append(f"{'':<17} {'total':<8} {sum(r['calls'] for r in rows):>5} {'':>6} ${total:>8.4f}")
    return "\n".join(lines)


def format_stages(rows: list[dict]) -> str:
    if not rows:
        return "No calls recorded for that run id."
    lines = [f"{'stage':<9} {'item':<5} {'calls':>5} {'in tokens':>10} {'out tokens':>10} {'cost':>9}"]
    for r in rows:
        lines.append(
            f"{r['stage']:<9} {r['item_key'] or '-':<5} {r['calls']:>5} {r['input_tokens']:>10,} "
            f"{r['output_tokens']:>10,} ${r['cost_usd']:>8.4f}"
        )
    return "\n".join(lines)


def main(argv: list[str]) -> None:
    load_dotenv()
    with get_connection() as conn:
        if argv:
            print(format_stages(stage_costs(conn, argv[0])))
        else:
            print(format_runs(run_summaries(conn)))


if __name__ == "__main__":
    main(sys.argv[1:])
