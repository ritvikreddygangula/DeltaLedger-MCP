"""Persists every chat call's usage and cost to the llm_calls table, and
reads it back aggregated per run and per stage.

A run is one script invocation (one run_pipeline for one ticker, say),
identified by a run_id the caller generates. run_label is a human-readable
tag for it, usually the ticker.
"""

from __future__ import annotations

from datetime import datetime, timezone

import psycopg

from ..llm.client import LLMUsage, UsageSink


def make_postgres_sink(conn: psycopg.Connection, run_id: str, run_label: str) -> UsageSink:
    if not run_id:
        raise ValueError("run_id is required")

    def sink(usage: LLMUsage) -> None:
        conn.execute(
            """INSERT INTO llm_calls (
                   run_id, run_label, stage, item_key, model, provider,
                   input_tokens, output_tokens, reasoning_tokens, cached_tokens,
                   cost_usd, latency_ms, succeeded, error, generation_id, created_at
               ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                run_id, run_label, usage.stage, usage.item_key, usage.model, usage.provider,
                usage.input_tokens, usage.output_tokens, usage.reasoning_tokens,
                usage.cached_tokens, usage.cost_usd, usage.latency_ms, usage.succeeded,
                usage.error, usage.generation_id, datetime.now(timezone.utc),
            ),
        )
        conn.commit()

    return sink


def run_summaries(conn: psycopg.Connection, limit: int = 20) -> list[dict]:
    return conn.execute(
        """SELECT run_id, run_label, min(created_at) AS started_at,
                  count(*) AS calls,
                  count(*) FILTER (WHERE NOT succeeded) AS failed_calls,
                  count(*) FILTER (WHERE cost_usd IS NULL) AS unpriced_calls,
                  COALESCE(sum(input_tokens), 0) AS input_tokens,
                  COALESCE(sum(output_tokens), 0) AS output_tokens,
                  COALESCE(sum(cost_usd), 0) AS cost_usd
           FROM llm_calls
           GROUP BY run_id, run_label
           ORDER BY started_at DESC
           LIMIT %s""",
        (limit,),
    ).fetchall()


def stage_costs(conn: psycopg.Connection, run_id: str) -> list[dict]:
    """Where one run's money went, most expensive (stage, section) first."""
    return conn.execute(
        """SELECT stage, item_key, count(*) AS calls,
                  COALESCE(sum(input_tokens), 0) AS input_tokens,
                  COALESCE(sum(output_tokens), 0) AS output_tokens,
                  COALESCE(sum(cost_usd), 0) AS cost_usd
           FROM llm_calls
           WHERE run_id = %s
           GROUP BY stage, item_key
           ORDER BY cost_usd DESC, stage, item_key""",
        (run_id,),
    ).fetchall()
