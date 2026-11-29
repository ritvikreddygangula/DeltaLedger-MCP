"""Fills in section text for filings that are stored without it. Free: it
only downloads from SEC EDGAR, and never adds filings.

Why not just re-run ingest_ticker? ingest_ticker fetches a company's two
*newest* 10-Ks. If the company has filed a new one since, that adds a third
filing, and the live report switches to a pair with no findings until the
paid pipeline runs again. This script only touches filings already stored.

Usage: uv run python -m scripts.backfill_sections
"""

from pathlib import PurePosixPath
from urllib.parse import urlparse

from dotenv import load_dotenv

from src.connectors.base import FilingMetadata
from src.connectors.section_parser import parse_10k_sections
from src.storage.db import filings_without_sections, get_connection, insert_sections


def _metadata(row: dict) -> FilingMetadata:
    return FilingMetadata(
        ticker=row["ticker"],
        cik=row["cik"],
        form_type=row["form_type"],
        filing_date=row["filing_date"].isoformat(),
        accession_number=row["accession_number"],
        primary_document=PurePosixPath(urlparse(row["source_url"]).path).name,
        source_url=row["source_url"],
    )


def backfill(conn, connector) -> None:
    for row in filings_without_sections(conn):
        html = connector.fetch_filing_document(_metadata(row))
        sections = parse_10k_sections(html)
        insert_sections(conn, row["id"], sections)
        print(f"{row['ticker']} {row['filing_date']}: tagged {[s.item_key for s in sections]}")


def main() -> None:
    from src.connectors.edgar import EDGARConnector

    load_dotenv()
    with get_connection() as conn:
        backfill(conn, EDGARConnector())


if __name__ == "__main__":
    main()
