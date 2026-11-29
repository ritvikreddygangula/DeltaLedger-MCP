"""The chunks table: pgvector embeddings plus a generated full-text column."""

from datetime import date


def _filing(conn) -> int:
    return conn.execute(
        """INSERT INTO filings (cik, ticker, form_type, filing_date, accession_number, source_url, fetched_at)
           VALUES (1, 'NKE', '10-K', %s, 'A-1', 'https://sec.example/a1', now()) RETURNING id""",
        (date(2025, 7, 17),),
    ).fetchone()["id"]


def test_chunks_table_exists_with_vector_column(pg_conn):
    row = pg_conn.execute(
        """SELECT format_type(atttypid, atttypmod) AS t FROM pg_attribute
           WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"""
    ).fetchone()
    assert row["t"] == "vector(1536)"


def test_chunks_tsv_is_generated(pg_conn):
    filing_id = _filing(pg_conn)
    pg_conn.execute(
        "INSERT INTO chunks (filing_id, item_key, chunk_index, text) VALUES (%s, '1A', 0, 'Tariffs raised costs')",
        (filing_id,),
    )
    row = pg_conn.execute(
        "SELECT tsv @@ websearch_to_tsquery('english', 'tariff') AS hit FROM chunks"
    ).fetchone()
    assert row["hit"] is True


def test_chunks_has_rls_enabled(pg_conn):
    row = pg_conn.execute(
        "SELECT relrowsecurity FROM pg_class WHERE relname = 'chunks' AND relkind = 'r'"
    ).fetchone()
    assert row["relrowsecurity"] is True


def test_chunks_cascade_on_filing_delete(pg_conn):
    filing_id = _filing(pg_conn)
    pg_conn.execute(
        "INSERT INTO chunks (filing_id, item_key, chunk_index, text) VALUES (%s, '7', 0, 'x')", (filing_id,)
    )
    pg_conn.execute("DELETE FROM filings WHERE id = %s", (filing_id,))
    assert pg_conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"] == 0


def test_chunk_position_is_unique(pg_conn):
    import psycopg
    import pytest

    filing_id = _filing(pg_conn)
    insert = "INSERT INTO chunks (filing_id, item_key, chunk_index, text) VALUES (%s, '7', 0, 'x')"
    pg_conn.execute(insert, (filing_id,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        pg_conn.execute(insert, (filing_id,))
