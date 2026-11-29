"""verify_quote: is this exact sentence really in a company's 10-K?

Pure SQL, no model call, so it costs nothing to run. Chunk text is stored
already normalized (src/quotes.normalize_for_match), and the quote goes
through the same function, so a plain substring test (strpos) is exact.
Quotes are capped at MAX_QUOTE_CHARS, the chunk overlap, which guarantees
any accepted quote lies whole inside a single chunk (src/rag/chunking.py).
"""

import psycopg

from ..quotes import normalize_for_match
from .chunking import CHUNK_OVERLAP

MIN_QUOTE_CHARS = 20
MAX_QUOTE_CHARS = CHUNK_OVERLAP  # 500
_CONTEXT_CHARS = 150


def _fail(reason: str) -> dict:
    return {"verified": False, "reason": reason, "matches": []}


def verify_quote(conn: psycopg.Connection, quote: str, ticker: str) -> dict:
    q = normalize_for_match(quote)
    t = ticker.strip().upper()
    if len(q) < MIN_QUOTE_CHARS:
        return _fail(f"quote must be at least {MIN_QUOTE_CHARS} characters")
    if len(q) > MAX_QUOTE_CHARS:
        return _fail(f"quote must be at most {MAX_QUOTE_CHARS} characters; split it into shorter quotes")
    if conn.execute("SELECT 1 FROM filings WHERE ticker = %s LIMIT 1", (t,)).fetchone() is None:
        return _fail(f"no filings stored for {t}")

    rows = conn.execute(
        """SELECT DISTINCT ON (fi.id, c.item_key)
                  c.id AS chunk_id, c.item_key, c.text, strpos(c.text, %(q)s) AS pos,
                  fi.ticker, fi.filing_date, fi.accession_number, fi.source_url
           FROM chunks c JOIN filings fi ON fi.id = c.filing_id
           WHERE fi.ticker = %(t)s AND strpos(c.text, %(q)s) > 0
           ORDER BY fi.id, c.item_key, c.chunk_index""",
        {"q": q, "t": t},
    ).fetchall()
    if not rows:
        return _fail(f"not found in {t}'s filings")

    matches = []
    for r in sorted(rows, key=lambda r: (r["filing_date"], r["item_key"]), reverse=True):
        start = r["pos"] - 1  # strpos is 1-based
        lo, hi = max(0, start - _CONTEXT_CHARS), start + len(q) + _CONTEXT_CHARS
        matches.append({
            "ticker": r["ticker"],
            "filing_date": r["filing_date"].isoformat(),
            "accession_number": r["accession_number"],
            "item_key": r["item_key"],
            "source_url": r["source_url"],
            "chunk_id": r["chunk_id"],
            "context": r["text"][lo:hi],
        })
    return {"verified": True, "reason": None, "matches": matches}
