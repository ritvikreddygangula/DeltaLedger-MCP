"""Answers a question from retrieved passages, keeping only what it can prove.

Used offline to precompute the website's sample answers (live questions go
through MCP, where the caller's own model writes the answer). The model must
cite each claim with [n] and quote the passage verbatim. Then, in code:
- a citation survives only if its chunk was retrieved for this question and
  its quote is word-for-word in that chunk;
- a sentence survives only if it carries at least one surviving citation;
- surviving citations are renumbered 1..n.
If nothing survives, the answer is NOT_ANSWERED rather than an unproven one.
"""

import re
from collections.abc import Callable

import psycopg
from openai import OpenAI
from pydantic import BaseModel

from ..llm.client import UsageSink, structured_completion
from ..quotes import contains_quote
from .search import search_chunks

MODEL = "openai/gpt-5.4-mini"
REASONING_EFFORT = "low"
MAX_OUTPUT_TOKENS = 4000
TOP_K = 6
NOT_ANSWERED = "The filings don't clearly answer this."

# Written against the stored filings: each topic appears in the company's
# 10-K text, and keyword search alone already ranks an answering passage
# first for each (checked against the stored chunks).
SAMPLE_QUESTIONS = [
    {"question": "Is Nike worried about tariffs?", "ticker": "NKE"},
    {"question": "Where does Johnson & Johnson's talc litigation stand?", "ticker": "JNJ"},
    {"question": "What is the Justice Department's case against Live Nation about?", "ticker": "LYV"},
    {"question": "What is Microsoft's partnership with OpenAI?", "ticker": "MSFT"},
    {"question": "What did Coca-Cola agree to pay for fairlife?", "ticker": "KO"},
    {"question": "What did Home Depot get from buying SRS?", "ticker": "HD"},
    {"question": "What cybersecurity risks does JPMorgan Chase describe?", "ticker": "JPM"},
    {"question": "How has the war in Ukraine affected Procter & Gamble?", "ticker": "PG"},
]

SYSTEM_PROMPT = """You answer questions about a company's SEC 10-K filing using \
ONLY the numbered passages given. Write 2-4 short sentences. End every sentence \
with one or more citation markers like [1] or [1][2]. For each marker n, the \
n-th entry of `citations` gives the chunk_id of the passage you relied on and \
an exact, word-for-word quote from it (one sentence or less) that supports the \
claim. Never paraphrase inside a quote. If the passages don't answer the \
question, return an empty citations list."""


class _Citation(BaseModel):
    chunk_id: int
    quote: str


class _AnswerSchema(BaseModel):
    answer: str
    citations: list[_Citation]


EmbedFn = Callable[[list[str]], list[list[float]]]


def _user_prompt(question: str, passages: list[dict]) -> str:
    blocks = "\n\n".join(
        f"[chunk_id={p['chunk_id']}] ({p['ticker']} 10-K filed {p['filing_date']}, Item {p['item_key']})\n{p['text']}"
        for p in passages
    )
    return f"QUESTION: {question}\n\nPASSAGES:\n\n{blocks}"


def _keep_proven(answer: str, citations: list[_Citation], passages: list[dict]) -> tuple[str, list[dict]]:
    by_id = {p["chunk_id"]: p for p in passages}
    renumber: dict[int, int] = {}
    kept: list[dict] = []
    for i, c in enumerate(citations, start=1):
        p = by_id.get(c.chunk_id)
        if p is None or not contains_quote(p["text"], c.quote):
            continue
        renumber[i] = len(kept) + 1
        kept.append({
            "n": len(kept) + 1, "quote": c.quote, "chunk_id": c.chunk_id, "ticker": p["ticker"],
            "filing_date": p["filing_date"], "item_key": p["item_key"], "source_url": p["source_url"],
        })

    # Models often put markers after the period ("claim. [1][2] Next...").
    # Move them before it so splitting on sentence ends keeps each marker
    # with the sentence it cites.
    answer = re.sub(r"([.!?])((?:\s*\[\d+\])+)", r"\2\1", answer.strip())
    sentences = []
    for sentence in re.split(r"(?<=[.!?])\s+", answer):
        markers = [int(m) for m in re.findall(r"\[(\d+)\]", sentence)]
        if not any(m in renumber for m in markers):
            continue
        sentence = re.sub(
            r"\s*\[(\d+)\]",
            lambda m: f" [{renumber[int(m.group(1))]}]" if int(m.group(1)) in renumber else "",
            sentence,
        )
        sentences.append(sentence.strip())
    used = {int(m) for s in sentences for m in re.findall(r"\[(\d+)\]", s)}
    return " ".join(sentences), [c for c in kept if c["n"] in used]


def answer_question(
    conn: psycopg.Connection,
    question: str,
    ticker: str,
    client: OpenAI,
    *,
    embed_fn: EmbedFn,
    on_usage: UsageSink | None = None,
) -> dict:
    [query_vec] = embed_fn([question])
    passages = search_chunks(conn, question, query_vec, ticker=ticker, k=TOP_K)
    result = structured_completion(
        client, model=MODEL, system=SYSTEM_PROMPT, user=_user_prompt(question, passages),
        schema=_AnswerSchema, reasoning_effort=REASONING_EFFORT, max_tokens=MAX_OUTPUT_TOKENS,
        stage="answer", item_key=None,
    )
    if on_usage is not None:
        on_usage(result.usage)

    answer, citations = ("", [])
    if result.parsed is not None:
        answer, citations = _keep_proven(result.parsed.answer, result.parsed.citations, passages)
    if not citations:
        answer, citations = NOT_ANSWERED, []
    return {"question": question, "ticker": ticker.upper(), "answer": answer, "citations": citations, "model": MODEL}
