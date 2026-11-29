import pytest

from src.connectors.base import FilingMetadata
from src.connectors.section_parser import TaggedSection
from src.storage.db import insert_sections, upsert_filing

DIM = 1536


def one_hot(i: int) -> list[float]:
    v = [0.0] * DIM
    v[i] = 1.0
    return v


def add_filing(conn, ticker="NKE", accession="A-1", filing_date="2025-07-17", sections=()) -> int:
    filing_id = upsert_filing(conn, FilingMetadata(
        ticker=ticker, cik=1, form_type="10-K", filing_date=filing_date,
        accession_number=accession, primary_document="x.htm",
        source_url=f"https://www.sec.gov/Archives/{accession}/x.htm",
    ))
    if sections:
        insert_sections(conn, filing_id, [TaggedSection(k, f"Item {k}.", body) for k, body in sections])
    return filing_id


@pytest.fixture
def seeded(pg_conn):
    """Three NKE chunks and one AAPL chunk, each with a distinct one-hot
    embedding, so vector order is fully determined by the query vector."""
    from src.rag.store import set_embeddings, upsert_chunks

    nke = add_filing(pg_conn)
    aapl = add_filing(pg_conn, ticker="AAPL", accession="B-1", filing_date="2025-10-31")
    upsert_chunks(pg_conn, nke, "1A", ["Tariffs could raise our product costs.", "Weather affects demand for apparel."])
    upsert_chunks(pg_conn, nke, "7", ["Tariff policy remains uncertain for footwear."])
    upsert_chunks(pg_conn, aapl, "1A", ["Tariffs on components may hurt margins."])
    ids = {r["text"]: r["id"] for r in pg_conn.execute("SELECT id, text FROM chunks").fetchall()}
    set_embeddings(pg_conn, [(cid, one_hot(i)) for i, cid in enumerate(sorted(ids.values()))], "test-model")
    return pg_conn, ids
