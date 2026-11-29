"""Precomputes the website's sample answers (frontend/sample_answers.json).

Billed, but only when you run it: one embedding and one gpt-5.4-mini call
per question, about $0.02 for all 8, recorded in llm_calls under the run
label "samples". The website then serves the JSON as a static file, so
visitors never trigger a model call.

Needs the chunks built first (scripts/build_chunks.py).

Usage: uv run python -m scripts.build_sample_answers
"""

import json
import uuid
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from src.llm.ledger import CostLedger
from src.rag.answer import SAMPLE_QUESTIONS, answer_question

OUT_PATH = Path(__file__).resolve().parent.parent / "frontend" / "sample_answers.json"


def build(conn: psycopg.Connection, client, embed_fn, out_path: Path = OUT_PATH, on_usage=None) -> dict:
    ledger = CostLedger(persist=on_usage)
    answers = [
        answer_question(conn, q["question"], q["ticker"], client, embed_fn=embed_fn, on_usage=ledger)
        for q in SAMPLE_QUESTIONS
    ]
    data = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "cost_usd": round(ledger.totals().cost_usd, 6),
        "answers": answers,
    }
    out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return data


def main() -> None:
    from src.embeddings.client import get_embeddings
    from src.llm.client import get_client
    from src.storage.db import get_connection
    from src.storage.llm_ledger import make_postgres_sink

    load_dotenv()
    with get_connection() as conn:
        sink = make_postgres_sink(conn, run_id=uuid.uuid4().hex, run_label="samples")
        data = build(conn, get_client(), partial(get_embeddings, on_usage=sink), on_usage=sink)
    unanswered = sum(1 for a in data["answers"] if not a["citations"])
    print(
        f"Wrote {OUT_PATH} ({len(data['answers'])} answers, {unanswered} without a provable answer, "
        f"${data['cost_usd']:.4f} for the answer calls)"
    )


if __name__ == "__main__":
    main()
