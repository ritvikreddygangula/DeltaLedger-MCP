import os

import pytest

from src.storage.db import get_connection, init_db


@pytest.fixture
def pg_conn():
    """A real Postgres connection with a freshly created schema.

    Points at TEST_DATABASE_URL, never DATABASE_URL, so a test run can't
    drop the tables in the real (Supabase) database. Skips locally when
    it's unset. CI sets REQUIRE_PG=1 so a missing database fails loudly
    instead of quietly skipping every integration test.
    """
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        if os.environ.get("REQUIRE_PG") == "1":
            pytest.fail("REQUIRE_PG=1 but TEST_DATABASE_URL is not set")
        pytest.skip("TEST_DATABASE_URL not set")
    conn = get_connection(dsn)
    conn.execute("DROP TABLE IF EXISTS chunks, llm_calls, findings, sections, llm_cache, filings CASCADE")
    conn.commit()
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def _no_retry_backoff(monkeypatch):
    """The chat client retries transient failures with exponential backoff.
    Tests that exercise those paths shouldn't sleep for real."""
    from tenacity import wait_none

    from src.llm import client

    monkeypatch.setattr(client._parse_with_retry.retry, "wait", wait_none())
    monkeypatch.setattr(client.embed_with_retry.retry, "wait", wait_none())
