"""Cuts every stored filing section into chunks and embeds the ones that
don't have an embedding yet. Safe to re-run: unchanged chunks keep their
embedding, so a second run costs nothing.

Billed (OpenRouter embeddings, about $0.05 for the 12 companies the first
time); every call is recorded in llm_calls under the run label "chunks".

Usage: uv run python -m scripts.build_chunks [TICKER ...]
"""

import sys
import uuid
from collections.abc import Callable
from functools import partial

import psycopg
from dotenv import load_dotenv

from src.embeddings.client import DEFAULT_MODEL, get_embeddings
from src.rag.chunking import chunk_text
from src.rag.store import chunks_missing_embeddings, set_embeddings, upsert_chunks

EmbedFn = Callable[[list[str]], list[list[float]]]
BATCH_SIZE = 64


def build(
    conn: psycopg.Connection,
    embed_fn: EmbedFn,
    tickers: list[str] | None = None,
    batch_size: int = BATCH_SIZE,
) -> dict:
    upper = [t.upper() for t in tickers] if tickers else None
    sections = conn.execute(
        """SELECT s.filing_id, s.item_key, s.body_text FROM sections s
           JOIN filings f ON f.id = s.filing_id
           WHERE %(t)s::text[] IS NULL OR f.ticker = ANY(%(t)s::text[])
           ORDER BY s.filing_id, s.item_key""",
        {"t": upper},
    ).fetchall()
    total = 0
    for s in sections:
        texts = chunk_text(s["body_text"])
        upsert_chunks(conn, s["filing_id"], s["item_key"], texts)
        total += len(texts)

    embedded = 0
    while batch := chunks_missing_embeddings(conn, batch_size):
        vectors = embed_fn([r["text"] for r in batch])
        set_embeddings(conn, [(r["id"], v) for r, v in zip(batch, vectors, strict=True)], DEFAULT_MODEL)
        embedded += len(batch)
    return {"chunks": total, "embedded": embedded}


def main(argv: list[str]) -> None:
    from src.llm.ledger import CostLedger
    from src.storage.db import get_connection, init_db
    from src.storage.llm_ledger import make_postgres_sink

    load_dotenv()
    with get_connection() as conn:
        init_db(conn)
        ledger = CostLedger(persist=make_postgres_sink(conn, run_id=uuid.uuid4().hex, run_label="chunks"))
        result = build(conn, partial(get_embeddings, on_usage=ledger), tickers=argv or None)
    print(
        f"{result['chunks']} chunks, {result['embedded']} newly embedded, "
        f"${ledger.totals().cost_usd:.4f} ({ledger.totals().calls} embedding calls)"
    )


if __name__ == "__main__":
    main(sys.argv[1:])
