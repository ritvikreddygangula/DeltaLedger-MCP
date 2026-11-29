import re

import pytest

from src.eval.retrieval_eval import FIXTURE_PATH, hit_rank, load_fixture, run, score
from src.rag.chunking import chunk_text
from src.rag.store import set_embeddings, upsert_chunks
from tests.rag.conftest import add_filing, one_hot

# Words too common to count as "sharing vocabulary" with a gold quote.
_STOP = {"what", "does", "could", "will", "that", "this", "with", "from", "have", "their", "about",
         "into", "than", "they", "when", "which", "would", "much", "ever", "after", "other", "more"}


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) >= 4 and w not in _STOP}


def test_hit_rank_finds_first_containing_result():
    results = [{"text": "nothing here"}, {"text": "We expect “tariffs”  to raise costs."}]
    assert hit_rank(results, 'expect "tariffs" to raise') == 2


def test_hit_rank_none_when_absent():
    assert hit_rank([{"text": "a"}, {"text": "b"}], "zzz") is None


def test_score_hit_at_k_and_mrr():
    assert score([1, 3, None, 6]) == {"hit_at_k": 0.5, "mrr": pytest.approx(0.375), "n": 4}


def test_score_empty():
    assert score([]) == {"hit_at_k": None, "mrr": None, "n": 0}


def test_fixture_shape():
    items = load_fixture(FIXTURE_PATH)
    assert len(items) == 24
    assert sum(i["kind"] == "paraphrase" for i in items) == 12
    assert sum(i["kind"] == "keyword" for i in items) == 12
    assert all(40 <= len(i["gold_quote"]) <= 300 for i in items)
    assert all(set(i) == {"kind", "ticker", "question", "gold_quote"} for i in items)


def test_paraphrase_questions_share_no_content_word_with_their_gold_quote():
    # Otherwise keyword search could find them and they wouldn't test meaning.
    for item in load_fixture(FIXTURE_PATH):
        if item["kind"] == "paraphrase":
            shared = _content_words(item["question"]) & _content_words(item["gold_quote"])
            assert not shared, (item["question"], shared)


def test_run_scores_each_mode_by_kind(pg_conn):
    fid = add_filing(pg_conn)
    upsert_chunks(pg_conn, fid, "1A", chunk_text("Tariffs could raise our product costs considerably."))
    upsert_chunks(pg_conn, fid, "7", chunk_text("Extreme weather can reduce demand for apparel."))
    rows = pg_conn.execute("SELECT id FROM chunks ORDER BY id").fetchall()
    set_embeddings(pg_conn, [(r["id"], one_hot(i)) for i, r in enumerate(rows)], "m")
    items = [
        {"kind": "keyword", "ticker": "NKE", "question": "tariffs costs", "gold_quote": "Tariffs could raise our product costs"},
        {"kind": "paraphrase", "ticker": "NKE", "question": "storms hurting sales", "gold_quote": "Extreme weather can reduce demand"},
    ]
    # Query vectors: the paraphrase points at the weather chunk (one_hot(1)).
    vectors = {"tariffs costs": one_hot(0), "storms hurting sales": one_hot(1)}

    out = run(pg_conn, items, lambda qs: [vectors[q] for q in qs])

    assert set(out) == {"vector", "keyword", "hybrid"}
    assert out["keyword"]["paraphrase"]["hit_at_k"] == 0.0  # no shared words
    assert out["vector"]["paraphrase"]["hit_at_k"] == 1.0
    assert out["hybrid"]["all"]["hit_at_k"] == 1.0
    assert out["hybrid"]["all"]["n"] == 2


def test_run_aborts_when_a_gold_quote_is_not_in_the_corpus(pg_conn):
    fid = add_filing(pg_conn)
    upsert_chunks(pg_conn, fid, "1A", chunk_text("Some text."))
    items = [{"kind": "keyword", "ticker": "NKE", "question": "q", "gold_quote": "a quote nobody ever wrote down"}]

    with pytest.raises(ValueError, match="not in the corpus"):
        run(pg_conn, items, lambda qs: [one_hot(0) for _ in qs])


def test_format_report_table_and_misses():
    from src.eval.retrieval_eval import format_report

    s = {"hit_at_k": 0.5, "mrr": 0.4, "n": 2}
    out = {m: {"all": s, "keyword": s, "paraphrase": s, "misses": []} for m in ("vector", "keyword", "hybrid")}
    out["hybrid"]["misses"] = ["Why do expensive mortgages matter?"]

    text = format_report(out)

    assert "| hybrid | 50% | 50% | 50% | 0.40 |" in text
    assert "- Why do expensive mortgages matter?" in text
