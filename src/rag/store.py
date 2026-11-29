"""Reads and writes the chunks table.

Embeddings travel as pgvector text literals ('[0.1,0.2,...]'::vector), so
no extra Python package is needed for the vector type.
"""

import psycopg


def to_vector_literal(v: list[float]) -> str:
    return "[" + ",".join(f"{x:g}" for x in v) + "]"


def upsert_chunks(conn: psycopg.Connection, filing_id: int, item_key: str, texts: list[str]) -> None:
    """Makes the stored chunks of one (filing, item) equal `texts`, keeping
    the embedding of any chunk whose text is unchanged, so a re-run only
    re-embeds what actually changed."""
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO chunks (filing_id, item_key, chunk_index, text)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (filing_id, item_key, chunk_index) DO UPDATE SET
                 text = EXCLUDED.text,
                 embedding = CASE WHEN chunks.text = EXCLUDED.text THEN chunks.embedding END,
                 embedding_model = CASE WHEN chunks.text = EXCLUDED.text THEN chunks.embedding_model END""",
            [(filing_id, item_key, i, t) for i, t in enumerate(texts)],
        )
        cur.execute(
            "DELETE FROM chunks WHERE filing_id = %s AND item_key = %s AND chunk_index >= %s",
            (filing_id, item_key, len(texts)),
        )
    conn.commit()


def chunks_missing_embeddings(conn: psycopg.Connection, limit: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id, text FROM chunks WHERE embedding IS NULL ORDER BY id LIMIT %s", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


def set_embeddings(conn: psycopg.Connection, rows: list[tuple[int, list[float]]], model: str) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            "UPDATE chunks SET embedding = %s::vector, embedding_model = %s WHERE id = %s",
            [(to_vector_literal(v), model, chunk_id) for chunk_id, v in rows],
        )
    conn.commit()
