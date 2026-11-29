"""Retrieval eval: does search put the right passage in the top 5?

24 hand-written questions (tests/fixtures/retrieval_eval.json), each with a
gold quote copied from the company's 10-K. A question is a hit at rank r if
the r-th result contains the gold quote. Matching on text, not chunk ids,
keeps the eval valid when the chunking changes.

Half the questions are "keyword" (they use the filing's own words) and half
are "paraphrase" (they share no content word with the gold quote; a test
enforces it), so the table shows what meaning-based search adds.

Costs one embedding call for all 24 questions (well under $0.001).

Usage: uv run python -m src.eval.retrieval_eval
"""

import json
from collections.abc import Callable
from pathlib import Path

import psycopg

from ..quotes import normalize_for_match
from ..rag.search import search_chunks

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "retrieval_eval.json"
REPORT_PATH = ROOT / "RETRIEVAL_EVAL.md"
K = 5
MODES = ("vector", "keyword", "hybrid")

EmbedFn = Callable[[list[str]], list[list[float]]]


def load_fixture(path: Path = FIXTURE_PATH) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def hit_rank(results: list[dict], gold_quote: str) -> int | None:
    gold = normalize_for_match(gold_quote)
    for rank, r in enumerate(results, start=1):
        if gold in normalize_for_match(r["text"]):
            return rank
    return None


def score(ranks: list[int | None], k: int = K) -> dict:
    if not ranks:
        return {"hit_at_k": None, "mrr": None, "n": 0}
    hits = [r for r in ranks if r is not None and r <= k]
    return {
        "hit_at_k": len(hits) / len(ranks),
        # MRR over every found rank, not just the top k (the top-k cut is
        # what hit_at_k measures).
        "mrr": sum(1 / r for r in ranks if r is not None) / len(ranks),
        "n": len(ranks),
    }


def _assert_gold_in_corpus(conn: psycopg.Connection, items: list[dict]) -> None:
    for item in items:
        found = conn.execute(
            """SELECT 1 FROM chunks c JOIN filings f ON f.id = c.filing_id
               WHERE f.ticker = %s AND strpos(c.text, %s) > 0 LIMIT 1""",
            (item["ticker"], normalize_for_match(item["gold_quote"])),
        ).fetchone()
        if found is None:
            raise ValueError(f"gold quote not in the corpus for {item['ticker']}: {item['gold_quote'][:60]!r}")


def run(conn: psycopg.Connection, items: list[dict], embed_fn: EmbedFn) -> dict:
    """Returns {mode: {"all"|"keyword"|"paraphrase": score, ..., "misses": [...]}}."""
    _assert_gold_in_corpus(conn, items)
    vectors = embed_fn([i["question"] for i in items])
    out: dict = {}
    for mode in MODES:
        ranks: list[tuple[dict, int | None]] = []
        for item, vec in zip(items, vectors, strict=True):
            results = search_chunks(conn, item["question"], vec, ticker=item["ticker"], k=K, mode=mode)
            ranks.append((item, hit_rank(results, item["gold_quote"])))
        out[mode] = {
            "all": score([r for _, r in ranks]),
            **{kind: score([r for i, r in ranks if i["kind"] == kind]) for kind in ("keyword", "paraphrase")},
            "misses": [i["question"] for i, r in ranks if r is None],
        }
    return out


def _pct(x: float | None) -> str:
    return "N/A" if x is None else f"{x:.0%}"


def format_report(out: dict) -> str:
    n = out["hybrid"]["all"]["n"]
    lines = [
        "# Retrieval Eval",
        "",
        (
            f"{n} questions over the stored 10-K chunks, each with a gold quote from the filing. "
            f"A hit means a top-{K} result contains the gold quote. Half the questions use the "
            "filing's own words (keyword); half share no content word with it (paraphrase)."
        ),
        "",
        f"| Mode | Hit@{K} all | Hit@{K} keyword | Hit@{K} paraphrase | MRR all |",
        "|---|---|---|---|---|",
    ]
    for mode in MODES:
        m = out[mode]
        lines.append(
            f"| {mode} | {_pct(m['all']['hit_at_k'])} | {_pct(m['keyword']['hit_at_k'])} | "
            f"{_pct(m['paraphrase']['hit_at_k'])} | {m['all']['mrr']:.2f} |"
        )
    lines += ["", "## Hybrid misses", ""]
    lines += [f"- {q}" for q in out["hybrid"]["misses"]] or ["None."]
    return "\n".join(lines) + "\n"


def main() -> None:
    from dotenv import load_dotenv

    from ..embeddings.client import get_embeddings
    from ..storage.db import get_connection

    load_dotenv()
    with get_connection() as conn:
        out = run(conn, load_fixture(), get_embeddings)
    REPORT_PATH.write_text(format_report(out), encoding="utf-8")
    for mode in MODES:
        print(f"{mode:8} hit@{K}={_pct(out[mode]['all']['hit_at_k'])}  mrr={out[mode]['all']['mrr']:.2f}")
    print(f"Report written to {REPORT_PATH}")


if __name__ == "__main__":
    main()
