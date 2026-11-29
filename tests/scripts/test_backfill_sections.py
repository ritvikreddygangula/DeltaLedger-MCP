from pathlib import Path

import scripts.backfill_sections as backfill
from src.connectors.base import FilingMetadata
from src.storage.db import upsert_filing

FIXTURE_HTML = (Path(__file__).parent.parent / "fixtures" / "sample_10k_trimmed.html").read_text()


class _FakeConnector:
    def __init__(self):
        self.fetched: list[str] = []

    def fetch_filing_document(self, filing: FilingMetadata) -> str:
        self.fetched.append(filing.source_url)
        return FIXTURE_HTML


def _filing(accession: str) -> FilingMetadata:
    return FilingMetadata(
        ticker="AAPL", cik=320193, form_type="10-K", filing_date="2025-10-31",
        accession_number=accession, primary_document="aapl-20250927.htm",
        source_url=f"https://www.sec.gov/Archives/edgar/data/320193/{accession}/aapl-20250927.htm",
    )


def test_backfill_inserts_sections_and_adds_no_filings(pg_conn):
    upsert_filing(pg_conn, _filing("A-1"))
    connector = _FakeConnector()

    backfill.backfill(pg_conn, connector)

    assert pg_conn.execute("SELECT count(*) AS n FROM filings").fetchone()["n"] == 1
    items = {r["item_key"] for r in pg_conn.execute("SELECT item_key FROM sections").fetchall()}
    assert items  # the fixture yields at least one tagged section
    assert connector.fetched == [_filing("A-1").source_url]


def test_backfill_skips_filings_that_already_have_sections(pg_conn):
    upsert_filing(pg_conn, _filing("A-1"))
    backfill.backfill(pg_conn, _FakeConnector())
    connector = _FakeConnector()

    backfill.backfill(pg_conn, connector)

    assert connector.fetched == []
