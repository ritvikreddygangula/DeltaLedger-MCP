"""The one model call the deployed API makes: embedding a search query.

It costs about $0.0000002 per query, but the server is public, so it is
capped anyway: at most MAX_SERVER_EMBEDS_PER_DAY per UTC day, counted from
the llm_calls ledger the calls are written to. Whenever an embedding isn't
available (no OPENROUTER_API_KEY, budget spent, OpenRouter erroring),
search runs keyword-only instead of failing.
"""

import os
from datetime import UTC, datetime

import psycopg

from ..embeddings.client import get_embeddings
from ..observability import get_logger
from ..storage.llm_ledger import make_postgres_sink

logger = get_logger(__name__)

MAX_SERVER_EMBEDS_PER_DAY = 2000


def _run_id() -> str:
    return f"mcp-{datetime.now(UTC).date().isoformat()}"


def embed_query_within_budget(conn: psycopg.Connection, query: str) -> list[float] | None:
    if not os.environ.get("OPENROUTER_API_KEY"):
        return None
    run_id = _run_id()
    used = conn.execute(
        "SELECT count(*) AS n FROM llm_calls WHERE run_id = %s AND stage = 'embed'", (run_id,)
    ).fetchone()["n"]
    if used >= MAX_SERVER_EMBEDS_PER_DAY:
        return None
    try:
        [vector] = get_embeddings(
            [query], on_usage=make_postgres_sink(conn, run_id=run_id, run_label="mcp"), retry=False
        )
    except Exception:  # any failure means "no embedding", never a failed search
        logger.exception("query embedding failed; falling back to keyword search")
        return None
    return vector
