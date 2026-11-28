"""Manual end-to-end verification -- NOT run in CI (needs data already
ingested via scripts/ingest_ticker.py into the Postgres at DATABASE_URL, a
real OPENROUTER_API_KEY for the billed classify and verify chat calls, and
OPENAI_API_KEY for embeddings). Every chat call's tokens and exact cost go
to the llm_calls table under a fresh run id; see scripts/cost_report.py. Runs the full align+classify+verify
LangGraph pipeline, prints the alignment report plus every finding's
classification AND verification result, then persists everything to the
`findings` table -- this is the first script in the project that writes its
own output back to the database, not just filings/sections.

Usage: uv run python -m scripts.run_pipeline AAPL
"""

import sys
import uuid

from dotenv import load_dotenv

from src.agents.graph import build_graph
from src.llm.ledger import CostLedger, format_summary
from src.storage.db import (
    get_connection,
    get_filing_sections,
    get_filings_for_ticker,
    init_db,
    insert_findings,
)
from src.storage.llm_ledger import make_postgres_sink


def main(ticker: str) -> None:
    load_dotenv()
    conn = get_connection()
    init_db(conn)  # idempotent (CREATE TABLE IF NOT EXISTS) -- ensures `findings` exists
    filings = get_filings_for_ticker(conn, ticker, form_type="10-K", limit=2)
    if len(filings) < 2:
        conn.close()
        raise SystemExit(
            f"Need 2 ingested 10-Ks for {ticker!r}, found {len(filings)}. "
            "Run scripts/ingest_ticker.py first."
        )
    older, newer = sorted(filings, key=lambda f: f["filing_date"])

    older_sections = get_filing_sections(conn, older["id"])
    newer_sections = get_filing_sections(conn, newer["id"])

    run_id = uuid.uuid4().hex
    ledger = CostLedger(persist=make_postgres_sink(conn, run_id=run_id, run_label=ticker.upper()))
    graph = build_graph(cache_conn=conn, on_usage=ledger)
    result = graph.invoke(
        {"older_sections": older_sections, "newer_sections": newer_sections}
    )

    print(
        f"{older['accession_number']} ({older['filing_date']}) -> "
        f"{newer['accession_number']} ({newer['filing_date']})"
    )
    for alignment in result["alignments"]:
        if alignment.status == "matched":
            print(
                f"  MATCHED  Item {alignment.older_section['item_key']} -> "
                f"Item {alignment.newer_section['item_key']}  "
                f"score={alignment.similarity:.4f}"
            )
        elif alignment.status == "removed":
            print(
                f"  REMOVED  Item {alignment.older_section['item_key']} "
                f"({alignment.older_section['heading_text']!r}) -- no match in newer filing"
            )
        else:
            print(
                f"  NEW      Item {alignment.newer_section['item_key']} "
                f"({alignment.newer_section['heading_text']!r}) -- not present in older filing"
            )

    verified_findings = result["verified_findings"]
    print(f"\n{len(verified_findings)} finding(s) after verification:")
    for vf in verified_findings:
        finding = vf.finding
        tier_note = (
            f"{finding.tier} -> {vf.final_tier}" if finding.tier != vf.final_tier else finding.tier
        )
        print(f"\n  [{tier_note.upper()}] Item {finding.item_key} -- {finding.category}")
        print(f"    classifier: {finding.reasoning}")
        print(
            f"    verifier (confidence={vf.confidence:.2f}, "
            f"excerpt_verified={vf.excerpt_verified}): {vf.verifier_reasoning}"
        )
        if finding.older_excerpt:
            print(f'    OLDER: "{finding.older_excerpt}"')
        if finding.newer_excerpt:
            print(f'    NEWER: "{finding.newer_excerpt}"')

    insert_findings(conn, older["id"], newer["id"], verified_findings)
    conn.close()

    unverified = sum(1 for vf in verified_findings if not vf.excerpt_verified)
    print(
        f"\nPersisted {len(verified_findings)} finding(s) to Postgres "
        f"({unverified} failed excerpt verification)."
    )
    print(f"\nLLM cost for run {run_id} (cache hits are free and not listed):")
    print(format_summary(ledger))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "AAPL")
