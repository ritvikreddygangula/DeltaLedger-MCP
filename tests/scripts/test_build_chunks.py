from scripts.build_chunks import build
from tests.rag.conftest import DIM, add_filing


class _CountingEmbedder:
    def __init__(self):
        self.calls: list[int] = []

    def __call__(self, texts):
        self.calls.append(len(texts))
        return [[1.0] + [0.0] * (DIM - 1) for _ in texts]


def test_build_chunks_embeds_only_missing(pg_conn):
    add_filing(pg_conn, sections=[("1A", "Risk. " * 1200), ("3", "No material legal proceedings.")])
    embed = _CountingEmbedder()

    first = build(pg_conn, embed, batch_size=2)
    second = build(pg_conn, embed, batch_size=2)

    n = pg_conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"]
    assert first == {"chunks": n, "embedded": n}
    assert second == {"chunks": n, "embedded": 0}
    assert sum(embed.calls) == n and max(embed.calls) <= 2
    assert pg_conn.execute("SELECT count(*) AS n FROM chunks WHERE embedding IS NULL").fetchone()["n"] == 0


def test_build_chunks_can_limit_to_tickers(pg_conn):
    add_filing(pg_conn, ticker="NKE", accession="A-1", sections=[("3", "Nike text.")])
    add_filing(pg_conn, ticker="AAPL", accession="B-1", sections=[("3", "Apple text.")])

    build(pg_conn, _CountingEmbedder(), tickers=["nke"])

    rows = pg_conn.execute(
        "SELECT DISTINCT f.ticker FROM chunks c JOIN filings f ON f.id = c.filing_id"
    ).fetchall()
    assert [r["ticker"] for r in rows] == ["NKE"]
