import pytest

from src.rag.search import MAX_K, SearchError, search_chunks
from tests.rag.conftest import one_hot

RESULT_KEYS = {"chunk_id", "ticker", "filing_date", "accession_number", "source_url", "item_key", "text", "score"}


def _texts(results):
    return [r["text"] for r in results]


def test_keyword_search_finds_exact_words(seeded):
    conn, _ = seeded

    results = search_chunks(conn, "weather", None, mode="keyword")

    assert _texts(results) == ["Weather affects demand for apparel."]
    assert set(results[0]) == RESULT_KEYS
    assert results[0]["filing_date"] == "2025-07-17"
    assert results[0]["ticker"] == "NKE"


def test_vector_search_orders_by_cosine(seeded):
    conn, ids = seeded
    target = sorted(ids.values())[1]  # the chunk embedded as one_hot(1)

    results = search_chunks(conn, "anything", one_hot(1), mode="vector")

    assert results[0]["chunk_id"] == target


def test_hybrid_ranks_chunk_found_by_both_first(seeded):
    conn, ids = seeded
    ordered = sorted(ids.values())
    vector_top = ids["Tariffs could raise our product costs."]
    both = ids["Tariff policy remains uncertain for footwear."]
    # Vector alone puts `vector_top` first; only `both` has the keyword.
    query_vec = one_hot(ordered.index(vector_top))
    assert search_chunks(conn, "footwear", query_vec, mode="vector", ticker="NKE")[0]["chunk_id"] == vector_top

    results = search_chunks(conn, "footwear", query_vec, mode="hybrid", ticker="NKE")

    assert results[0]["chunk_id"] == both
    assert results[0]["score"] > results[1]["score"]


def test_search_without_embedding_runs_keyword(seeded):
    conn, _ = seeded

    assert _texts(search_chunks(conn, "weather", None, mode="hybrid")) == ["Weather affects demand for apparel."]


def test_search_ticker_case_insensitive(seeded):
    conn, _ = seeded

    results = search_chunks(conn, "tariffs", None, ticker="aapl")

    assert {r["ticker"] for r in results} == {"AAPL"}
    assert search_chunks(conn, "tariffs", None, ticker="ZZZZ") == []


def test_search_filters_item_key(seeded):
    conn, _ = seeded

    results = search_chunks(conn, "tariff", None, ticker="NKE", item_key="7")

    assert _texts(results) == ["Tariff policy remains uncertain for footwear."]


@pytest.mark.parametrize("bad", ["", "   ", "x" * 301, "?!...--"])
def test_search_rejects_bad_queries(seeded, bad):
    conn, _ = seeded

    with pytest.raises(SearchError):
        search_chunks(conn, bad, None)


def test_search_clamps_k(seeded):
    conn, ids = seeded
    assert MAX_K == 10

    assert len(search_chunks(conn, "x", one_hot(0), mode="vector", k=50)) == len(ids)  # all 4, <= 10
    assert len(search_chunks(conn, "x", one_hot(0), mode="vector", k=0)) == 1


def test_keyword_search_handles_natural_questions(seeded):
    # Filings say "we", not the company name, and never "worried": requiring
    # every word (AND) found nothing for plain-language questions.
    conn, _ = seeded

    results = search_chunks(conn, "Is Nike worried about tariffs?", None, ticker="NKE", mode="keyword")

    assert results and "ariff" in results[0]["text"]


def test_keyword_search_ranks_chunks_matching_more_words_first(seeded):
    conn, _ = seeded

    results = search_chunks(conn, "tariff policy footwear", None, ticker="NKE", mode="keyword")

    assert results[0]["text"] == "Tariff policy remains uncertain for footwear."
    assert len(results) == 2  # the other tariff chunk still matches on one word


def test_keyword_search_ignores_words_common_across_the_company(pg_conn):
    # A word in most of a company's chunks (its own name, "company", "fiscal")
    # can't tell passages apart; matching on it just returns noise.
    from src.rag.search import MAX_TERM_SHARE
    from src.rag.store import upsert_chunks
    from tests.rag.conftest import add_filing

    assert MAX_TERM_SHARE == 0.10
    fid = add_filing(pg_conn)
    upsert_chunks(pg_conn, fid, "8", [f"Nike Nike Nike reported figure {i}." for i in range(30)])
    upsert_chunks(pg_conn, fid, "1A", ["Tariffs raise costs."])

    results = search_chunks(pg_conn, "Nike tariffs", None, ticker="NKE", mode="keyword")

    assert [r["text"] for r in results] == ["Tariffs raise costs."]
