import json
from types import SimpleNamespace

from src.rag.answer import NOT_ANSWERED, SAMPLE_QUESTIONS, answer_question
from src.rag.chunking import chunk_text
from src.rag.store import set_embeddings, upsert_chunks
from tests.rag.conftest import add_filing, one_hot

TARIFF = "We expect to incur a material gross incremental increase to Cost of sales from tariffs."
WEATHER = "Unseasonal weather can reduce demand for our apparel in some quarters."


def _corpus(conn) -> dict[str, int]:
    fid = add_filing(conn)
    upsert_chunks(conn, fid, "7", chunk_text(TARIFF))
    upsert_chunks(conn, fid, "1A", chunk_text(WEATHER))
    rows = conn.execute("SELECT id, text FROM chunks ORDER BY id").fetchall()
    set_embeddings(conn, [(r["id"], one_hot(i)) for i, r in enumerate(rows)], "m")
    return {r["text"]: r["id"] for r in rows}


class _StubClient:
    """Returns a fixed answer; records the prompt it was sent."""

    def __init__(self, answer: str, citations: list[tuple[int, str]]):
        self.answer, self.citations, self.calls = answer, citations, []
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        schema = kwargs["response_format"]
        parsed = schema(answer=self.answer, citations=[{"chunk_id": c, "quote": q} for c, q in self.citations])
        return SimpleNamespace(id="g", provider="OpenAI",
                               choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))],
                               usage=SimpleNamespace(prompt_tokens=100, completion_tokens=30, cost=0.0004))


def _embed(texts, on_usage=None):
    return [one_hot(0) for _ in texts]


def _ask(conn, client):
    return answer_question(conn, "Is Nike worried about tariffs?", "NKE", client, embed_fn=_embed)


def test_answer_keeps_verified_citations(pg_conn):
    ids = _corpus(pg_conn)
    client = _StubClient("Yes, tariffs will raise its costs [1].", [(ids[TARIFF], "a material gross incremental increase to Cost of sales")])

    out = _ask(pg_conn, client)

    assert out["answer"] == "Yes, tariffs will raise its costs [1]."
    [c] = out["citations"]
    assert (c["n"], c["ticker"], c["item_key"], c["filing_date"]) == (1, "NKE", "7", "2025-07-17")
    assert c["source_url"].startswith("https://www.sec.gov/")
    assert set(out) == {"question", "ticker", "answer", "citations", "model"}
    assert str(ids[TARIFF]) in client.calls[0]["messages"][1]["content"]  # passages were in the prompt


def test_answer_drops_fabricated_quote_and_its_sentence(pg_conn):
    ids = _corpus(pg_conn)
    client = _StubClient(
        "Tariffs will raise costs [1]. Nike also plans layoffs [2].",
        [(ids[TARIFF], "a material gross incremental increase"), (ids[TARIFF], "we will lay off ten thousand people")],
    )

    out = _ask(pg_conn, client)

    assert out["answer"] == "Tariffs will raise costs [1]."
    assert [c["n"] for c in out["citations"]] == [1]


def test_answer_drops_citation_to_unretrieved_chunk(pg_conn):
    _corpus(pg_conn)
    client = _StubClient("Tariffs will raise costs [1].", [(999_999, "a material gross incremental increase")])

    out = _ask(pg_conn, client)

    assert out["answer"] == NOT_ANSWERED and out["citations"] == []


def test_answer_renumbers_surviving_citations(pg_conn):
    ids = _corpus(pg_conn)
    client = _StubClient(
        "Bad claim [1]. Tariffs will raise costs [2]. Weather matters too [3].",
        [(ids[TARIFF], "not in the filing at all, made up"),
         (ids[TARIFF], "a material gross incremental increase"),
         (ids[WEATHER], "Unseasonal weather can reduce demand")],
    )

    out = _ask(pg_conn, client)

    assert out["answer"] == "Tariffs will raise costs [1]. Weather matters too [2]."
    assert [(c["n"], c["item_key"]) for c in out["citations"]] == [(1, "7"), (2, "1A")]


def test_sentence_without_any_citation_is_dropped(pg_conn):
    ids = _corpus(pg_conn)
    client = _StubClient("Nike is a shoe company. Tariffs will raise costs [1].", [(ids[TARIFF], "a material gross incremental increase")])

    assert _ask(pg_conn, client)["answer"] == "Tariffs will raise costs [1]."


def test_answer_with_no_surviving_citation_says_not_answered(pg_conn):
    _corpus(pg_conn)

    out = _ask(pg_conn, _StubClient("Something [1].", []))

    assert out == {"question": "Is Nike worried about tariffs?", "ticker": "NKE",
                   "answer": NOT_ANSWERED, "citations": [], "model": out["model"]}


def test_sample_questions_shape():
    assert len(SAMPLE_QUESTIONS) == 8
    assert len({q["ticker"] for q in SAMPLE_QUESTIONS}) >= 6
    assert all(set(q) == {"question", "ticker"} for q in SAMPLE_QUESTIONS)


def test_build_sample_answers_writes_the_site_json(pg_conn, tmp_path, monkeypatch):
    import scripts.build_sample_answers as script

    ids = _corpus(pg_conn)
    monkeypatch.setattr(script, "SAMPLE_QUESTIONS", [{"question": "Is Nike worried about tariffs?", "ticker": "NKE"}])
    client = _StubClient("Tariffs will raise costs [1].", [(ids[TARIFF], "a material gross incremental increase")])
    out_path = tmp_path / "sample_answers.json"

    script.build(pg_conn, client, _embed, out_path)

    data = json.loads(out_path.read_text())
    assert set(data) == {"generated_at", "cost_usd", "answers"}
    assert data["cost_usd"] == 0.0004
    assert data["answers"][0]["citations"][0]["n"] == 1


def test_markers_after_the_period_stay_with_their_sentence(pg_conn):
    # Real failure from the first sample-answer run: the model wrote
    # "sentence. [1][2] Next sentence." Splitting after the period moved
    # [1][2] onto the next sentence, which dropped the first one and
    # misattributed the citations.
    ids = _corpus(pg_conn)
    client = _StubClient(
        "Tariffs will raise costs. [1][2] Weather matters too. [2]",
        [(ids[TARIFF], "a material gross incremental increase"),
         (ids[WEATHER], "Unseasonal weather can reduce demand")],
    )

    out = _ask(pg_conn, client)

    assert out["answer"] == "Tariffs will raise costs [1] [2]. Weather matters too [2]."
    assert [c["n"] for c in out["citations"]] == [1, 2]
