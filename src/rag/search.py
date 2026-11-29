"""Hybrid retrieval over the chunks table.

Two rankers run in one SQL statement and are merged with reciprocal rank
fusion (RRF): score = sum over rankers of 1 / (RRF_K + rank).
- vector: cosine distance between the query embedding and each chunk's
  (finds "trade costs" for a question about "tariffs");
- keyword: Postgres full-text search (finds exact names and figures).
RRF needs only ranks, not comparable scores, which is why it suits mixing a
distance with a text-rank. A chunk both rankers like rises to the top.

With no query embedding (no API key on the server, or the daily budget is
spent), every mode runs as keyword-only.
"""

import re
from typing import Literal

import psycopg

from .store import to_vector_literal

RRF_K = 60
CANDIDATES = 40  # each ranker's top-N fed into the fusion
MAX_K = 10
MAX_QUERY_CHARS = 300

Mode = Literal["hybrid", "vector", "keyword"]


class SearchError(ValueError):
    """A query the search refuses (empty, too long, nothing searchable)."""


_FILTERED = """
f AS (SELECT c.id, c.item_key, c.text, c.embedding, c.tsv,
             fi.ticker, fi.filing_date, fi.accession_number, fi.source_url
      FROM chunks c JOIN filings fi ON fi.id = c.filing_id
      WHERE (%(ticker)s::text IS NULL OR fi.ticker = upper(%(ticker)s::text))
        AND (%(item)s::text IS NULL OR c.item_key = %(item)s::text))"""

_VECTOR = f"""
v AS (SELECT id, row_number() OVER (ORDER BY embedding <=> %(q)s::vector, id) AS r
      FROM f WHERE embedding IS NOT NULL
      ORDER BY embedding <=> %(q)s::vector, id LIMIT {CANDIDATES})"""

_KEYWORD = f"""
kw AS (SELECT id, row_number() OVER (ORDER BY ts_rank_cd(tsv, query) DESC, id) AS r
       FROM f, websearch_to_tsquery('english', %(text)s) AS query
       WHERE tsv @@ query
       ORDER BY ts_rank_cd(tsv, query) DESC, id LIMIT {CANDIDATES})"""


def validate_query(query: str) -> str:
    q = query.strip()
    if not q:
        raise SearchError("query is empty")
    if len(q) > MAX_QUERY_CHARS:
        raise SearchError(f"query is longer than {MAX_QUERY_CHARS} characters")
    if not re.search(r"\w", q):
        raise SearchError("query has no letters or digits to search for")
    return q


def search_chunks(
    conn: psycopg.Connection,
    query: str,
    query_embedding: list[float] | None,
    *,
    ticker: str | None = None,
    item_key: str | None = None,
    k: int = 5,
    mode: Mode = "hybrid",
) -> list[dict]:
    text = validate_query(query)
    k = max(1, min(k, MAX_K))
    if query_embedding is None:
        mode = "keyword"

    ctes, joins, terms, hit = [_FILTERED], [], [], []
    if mode in ("hybrid", "vector"):
        ctes.append(_VECTOR)
        joins.append("LEFT JOIN v ON v.id = f.id")
        terms.append(f"COALESCE(1.0 / ({RRF_K} + v.r), 0)")
        hit.append("v.id IS NOT NULL")
    if mode in ("hybrid", "keyword"):
        ctes.append(_KEYWORD)
        joins.append("LEFT JOIN kw ON kw.id = f.id")
        terms.append(f"COALESCE(1.0 / ({RRF_K} + kw.r), 0)")
        hit.append("kw.id IS NOT NULL")

    sql = (
        "WITH " + ",".join(ctes) + f"""
        SELECT f.id AS chunk_id, f.ticker, f.filing_date, f.accession_number, f.source_url,
               f.item_key, f.text, ({' + '.join(terms)})::float AS score
        FROM f {' '.join(joins)}
        WHERE {' OR '.join(hit)}
        ORDER BY score DESC, f.id
        LIMIT %(k)s"""
    )
    params = {
        "ticker": ticker,
        "item": item_key,
        "text": text,
        "k": k,
        "q": to_vector_literal(query_embedding) if query_embedding is not None else None,
    }
    rows = conn.execute(sql, params).fetchall()
    return [{**dict(r), "filing_date": r["filing_date"].isoformat()} for r in rows]
