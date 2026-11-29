from src.rag.store import (
    chunks_missing_embeddings,
    set_embeddings,
    to_vector_literal,
    upsert_chunks,
)
from tests.rag.conftest import add_filing, one_hot


def _rows(conn):
    return conn.execute(
        "SELECT chunk_index, text, embedding IS NOT NULL AS has_emb, embedding_model FROM chunks ORDER BY chunk_index"
    ).fetchall()


def test_to_vector_literal():
    assert to_vector_literal([0.1, 2.0, -3.5]) == "[0.1,2,-3.5]"


def test_upsert_keeps_embedding_when_text_unchanged(pg_conn):
    fid = add_filing(pg_conn)
    upsert_chunks(pg_conn, fid, "1A", ["alpha", "beta"])
    set_embeddings(pg_conn, [(r["id"], one_hot(0)) for r in chunks_missing_embeddings(pg_conn, 10)], "m")

    upsert_chunks(pg_conn, fid, "1A", ["alpha", "beta"])

    assert [r["has_emb"] for r in _rows(pg_conn)] == [True, True]
    assert chunks_missing_embeddings(pg_conn, 10) == []


def test_upsert_clears_embedding_when_text_changes(pg_conn):
    fid = add_filing(pg_conn)
    upsert_chunks(pg_conn, fid, "1A", ["alpha", "beta"])
    set_embeddings(pg_conn, [(r["id"], one_hot(0)) for r in chunks_missing_embeddings(pg_conn, 10)], "m")

    upsert_chunks(pg_conn, fid, "1A", ["alpha", "BETA changed"])

    assert [(r["text"], r["has_emb"], r["embedding_model"]) for r in _rows(pg_conn)] == [
        ("alpha", True, "m"), ("BETA changed", False, None),
    ]


def test_upsert_deletes_surplus_chunks(pg_conn):
    fid = add_filing(pg_conn)
    upsert_chunks(pg_conn, fid, "1A", ["a", "b", "c"])

    upsert_chunks(pg_conn, fid, "1A", ["a"])

    assert [r["text"] for r in _rows(pg_conn)] == ["a"]


def test_upsert_is_scoped_to_one_item(pg_conn):
    fid = add_filing(pg_conn)
    upsert_chunks(pg_conn, fid, "1A", ["risk"])
    upsert_chunks(pg_conn, fid, "7", ["mdna"])

    upsert_chunks(pg_conn, fid, "1A", [])

    assert [r["text"] for r in _rows(pg_conn)] == ["mdna"]


def test_chunks_missing_embeddings_respects_limit(pg_conn):
    fid = add_filing(pg_conn)
    upsert_chunks(pg_conn, fid, "1A", ["a", "b", "c"])

    rows = chunks_missing_embeddings(pg_conn, 2)

    assert len(rows) == 2 and set(rows[0]) == {"id", "text"}
