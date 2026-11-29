from src.rag.chunking import CHUNK_SIZE, chunk_text
from src.rag.store import upsert_chunks
from src.rag.verify import MAX_QUOTE_CHARS, MIN_QUOTE_CHARS, verify_quote
from tests.rag.conftest import add_filing

SENTENCE = "We expect to incur a material gross incremental increase to “Cost of sales” from tariffs."


def _seed(conn, text=SENTENCE, ticker="NKE", accession="A-1", filing_date="2025-07-17", item="7"):
    fid = add_filing(conn, ticker=ticker, accession=accession, filing_date=filing_date)
    upsert_chunks(conn, fid, item, chunk_text(text))
    return fid


def test_limits_match_the_plan():
    assert (MIN_QUOTE_CHARS, MAX_QUOTE_CHARS) == (20, 500)


def test_verify_quote_found_returns_location(pg_conn):
    _seed(pg_conn)

    result = verify_quote(pg_conn, "a material gross incremental increase", "NKE")

    assert result["verified"] is True and result["reason"] is None
    [match] = result["matches"]
    assert (match["ticker"], match["item_key"], match["filing_date"], match["accession_number"]) == (
        "NKE", "7", "2025-07-17", "A-1",
    )
    assert match["source_url"].startswith("https://www.sec.gov/")
    assert "a material gross incremental increase" in match["context"]


def test_verify_quote_not_found(pg_conn):
    _seed(pg_conn)

    result = verify_quote(pg_conn, "a material net incremental decrease", "NKE")

    assert result == {"verified": False, "reason": "not found in NKE's filings", "matches": []}


def test_verify_quote_matches_typographic_variants(pg_conn):
    _seed(pg_conn)

    assert verify_quote(pg_conn, 'increase to "Cost of sales"  from tariffs', "nke")["verified"] is True


def test_verify_quote_across_chunk_boundary(pg_conn):
    words = " ".join(f"word{i}" for i in range(2000))  # no sentence ends: cuts land at CHUNK_SIZE
    _seed(pg_conn, text=words)
    quote = words[CHUNK_SIZE - 200:CHUNK_SIZE + 200]

    assert verify_quote(pg_conn, quote, "NKE")["verified"] is True


def test_verify_quote_too_short_and_too_long(pg_conn):
    _seed(pg_conn)

    short = verify_quote(pg_conn, "tariffs", "NKE")
    long = verify_quote(pg_conn, "x" * 501, "NKE")

    assert short["verified"] is False and "at least 20" in short["reason"]
    assert long["verified"] is False and "at most 500" in long["reason"]


def test_verify_quote_unknown_ticker(pg_conn):
    _seed(pg_conn)

    result = verify_quote(pg_conn, "a material gross incremental increase", "ZZZZ")

    assert result == {"verified": False, "reason": "no filings stored for ZZZZ", "matches": []}


def test_verify_quote_reports_both_years_when_unchanged(pg_conn):
    _seed(pg_conn, accession="A-1", filing_date="2025-07-17")
    _seed(pg_conn, accession="A-0", filing_date="2024-07-18")

    result = verify_quote(pg_conn, "a material gross incremental increase", "NKE")

    assert [m["filing_date"] for m in result["matches"]] == ["2025-07-17", "2024-07-18"]


def test_verify_quote_one_match_per_filing_item(pg_conn):
    # The quote sits in the overlap of two chunks of the same section.
    words = " ".join(f"word{i}" for i in range(2000))
    _seed(pg_conn, text=words)
    chunks = chunk_text(words)
    quote = chunks[1][:100]  # inside chunk 0's tail and chunk 1's head

    assert len(verify_quote(pg_conn, quote, "NKE")["matches"]) == 1
