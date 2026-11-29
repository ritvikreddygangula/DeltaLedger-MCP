from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from mcp import Client

import src.api.mcp_server as mcp_server_module
import src.api.query_embedding as qe
from src.api.mcp_server import mcp
from src.api.rest import _get_conn, app
from src.rag.chunking import chunk_text
from src.rag.store import set_embeddings, upsert_chunks
from tests.rag.conftest import add_filing, one_hot

SENTENCE = "We expect to incur a material gross incremental increase to Cost of sales from tariffs."


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def corpus(pg_conn, patch_connection):
    fid = add_filing(pg_conn)
    upsert_chunks(pg_conn, fid, "7", chunk_text(SENTENCE))
    upsert_chunks(pg_conn, fid, "1A", chunk_text("Weather affects demand for apparel."))
    rows = pg_conn.execute("SELECT id FROM chunks ORDER BY id").fetchall()
    set_embeddings(pg_conn, [(r["id"], one_hot(i)) for i, r in enumerate(rows)], "test-model")
    patch_connection(mcp_server_module, pg_conn)
    return pg_conn


class _StubEmbed:
    def __init__(self, vector=None, raises=None):
        self.calls = 0
        self._vector = vector if vector is not None else one_hot(0)
        self._raises = raises

    def __call__(self, texts, on_usage=None, retry=True):
        self.calls += 1
        if self._raises:
            raise self._raises
        if on_usage is not None:
            from src.llm.client import LLMUsage

            on_usage(LLMUsage(
                stage="embed", item_key=None, model="text-embedding-3-small", provider="OpenAI",
                input_tokens=5, output_tokens=None, reasoning_tokens=None, cached_tokens=None,
                cost_usd=1e-07, latency_ms=10.0, succeeded=True,
            ))
        return [self._vector for _ in texts]


@pytest.fixture
def stub_embed(monkeypatch):
    stub = _StubEmbed()
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(qe, "get_embeddings", stub)
    return stub


async def _search(**args):
    async with Client(mcp, raise_exceptions=True) as client:
        result = await client.call_tool("search_filings", args)
    return result.structured_content


def test_budget_constant_matches_the_plan():
    assert qe.MAX_SERVER_EMBEDS_PER_DAY == 2000


@pytest.mark.anyio
async def test_search_tool_hybrid_with_embedding(corpus, stub_embed):
    out = await _search(query="tariffs and cost of sales", ticker="nke")

    assert out["mode"] == "hybrid"
    assert stub_embed.calls == 1
    assert out["results"][0]["item_key"] == "7"
    assert set(out["results"][0]) >= {"chunk_id", "text", "source_url", "filing_date", "score"}


@pytest.mark.anyio
async def test_search_tool_falls_back_to_keyword_without_key(corpus, stub_embed, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")

    out = await _search(query="tariffs")

    assert out["mode"] == "keyword"
    assert stub_embed.calls == 0
    assert [r["item_key"] for r in out["results"]] == ["7"]


@pytest.mark.anyio
async def test_search_tool_falls_back_when_embedding_fails(corpus, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(qe, "get_embeddings", _StubEmbed(raises=RuntimeError("OpenRouter down")))

    assert (await _search(query="tariffs"))["mode"] == "keyword"


@pytest.mark.anyio
async def test_search_tool_falls_back_when_daily_budget_spent(corpus, stub_embed):
    run_id = f"mcp-{datetime.now(UTC).date().isoformat()}"
    corpus.execute(
        """INSERT INTO llm_calls (run_id, run_label, stage, model, latency_ms, succeeded, created_at)
           SELECT %s, 'mcp', 'embed', 'm', 1, true, now() FROM generate_series(1, 2000)""",
        (run_id,),
    )
    corpus.commit()

    out = await _search(query="tariffs")

    assert out["mode"] == "keyword"
    assert stub_embed.calls == 0


@pytest.mark.anyio
async def test_search_tool_records_embed_cost_in_ledger(corpus, stub_embed):
    await _search(query="tariffs")

    row = corpus.execute("SELECT run_id, run_label, stage FROM llm_calls").fetchone()
    assert row == {"run_id": f"mcp-{datetime.now(UTC).date().isoformat()}", "run_label": "mcp", "stage": "embed"}


@pytest.mark.anyio
async def test_search_tool_bad_query_is_tool_error_and_costs_nothing(corpus, stub_embed):
    async with Client(mcp, raise_exceptions=True) as client:
        result = await client.call_tool("search_filings", {"query": "   "})

    assert result.is_error is True
    assert "empty" in result.content[0].text
    assert stub_embed.calls == 0


@pytest.mark.anyio
async def test_verify_tool_and_rest_endpoint_agree(corpus):
    quote = "a material gross incremental increase to Cost of sales"

    async with Client(mcp, raise_exceptions=True) as client:
        tool = (await client.call_tool("verify_quote", {"quote": quote, "ticker": "NKE"})).structured_content

    app.dependency_overrides[_get_conn] = lambda: corpus
    try:
        rest = TestClient(app).get("/verify", params={"ticker": "NKE", "quote": quote}).json()
    finally:
        app.dependency_overrides.clear()

    assert tool["verified"] is True
    assert rest == tool


@pytest.mark.anyio
async def test_search_tool_does_not_wait_out_rate_limits(corpus, monkeypatch):
    # A live request must fall back to keyword search at once, not sit in a
    # minutes-long rate-limit backoff: the server embeds with a single try.
    import httpx
    import openai

    from src.llm import client as llm_client

    request = httpx.Request("POST", "https://openrouter.ai/api/v1/embeddings")
    calls = []

    def create(**kwargs):
        calls.append(1)
        raise openai.APIStatusError("rate limited", response=httpx.Response(429, request=request), body=None)

    fake = type("C", (), {"embeddings": type("E", (), {"create": staticmethod(create)})()})()
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(llm_client, "get_client", lambda: fake)
    import src.embeddings.client as emb

    monkeypatch.setattr(emb, "get_client", lambda: fake)

    out = await _search(query="tariffs")

    assert out["mode"] == "keyword"
    assert len(calls) == 1
