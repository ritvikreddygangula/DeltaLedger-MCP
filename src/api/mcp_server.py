from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ..observability import get_logger, timed
from ..rag.search import SearchError, search_chunks, validate_query
from ..rag.verify import verify_quote as verify_quote_in_filings
from .db_pool import connection
from .queries import get_finding, get_report, list_curated_tickers
from .query_embedding import embed_query_within_budget

logger = get_logger(__name__)

mcp = MCPServer("materiality-engine")


@mcp.tool()
def list_tickers() -> list[str]:
    """Lists the curated tickers with cached materiality analysis available."""
    with timed(logger, "mcp_tool_call", tool="list_tickers") as extra:
        with connection() as conn:
            result = list_curated_tickers(conn)
        extra["ticker_count"] = len(result)
        return result


@mcp.tool()
def get_materiality_report(ticker: str) -> dict[str, Any]:
    """Returns the cached materiality analysis comparing a curated ticker's
    two most recent 10-K filings: both filings plus every finding (category,
    materiality tier, reasoning, confidence, and source excerpts).
    """
    with timed(logger, "mcp_tool_call", tool="get_materiality_report", ticker=ticker) as extra:
        with connection() as conn:
            report = get_report(conn, ticker)
        extra["found"] = report is not None
        if report is None:
            raise ToolError(f"No report available for ticker {ticker!r}")
        return report


@mcp.tool()
def get_finding_citation(finding_id: int) -> dict[str, Any]:
    """Returns a single finding's full detail (source citation, confidence,
    reasoning) by its id.
    """
    with timed(logger, "mcp_tool_call", tool="get_finding_citation", finding_id=finding_id) as extra:
        with connection() as conn:
            finding = get_finding(conn, finding_id)
        extra["found"] = finding is not None
        if finding is None:
            raise ToolError(f"No finding with id {finding_id}")
        return finding


@mcp.tool()
def search_filings(
    query: str, ticker: str | None = None, item_key: str | None = None, k: int = 5
) -> dict[str, Any]:
    """Searches the curated companies' 10-K text (Items 1A risk factors, 3
    legal proceedings, 7 MD&A, 8 financial statements) and returns the most
    relevant passages, each with its company, filing date, item and SEC link.
    Returns passages, not answers: write your answer from them, and call
    verify_quote on every sentence you quote before presenting it.
    `mode` is "hybrid" (meaning + keyword) or "keyword" when meaning search
    is unavailable.
    """
    with timed(logger, "mcp_tool_call", tool="search_filings", ticker=ticker) as extra:
        try:
            validate_query(query)  # before paying for an embedding
        except SearchError as exc:
            raise ToolError(str(exc)) from exc
        with connection() as conn:
            embedding = embed_query_within_budget(conn, query)
            results = search_chunks(conn, query, embedding, ticker=ticker, item_key=item_key, k=k)
        mode = "hybrid" if embedding is not None else "keyword"
        extra["mode"] = mode
        extra["result_count"] = len(results)
        return {"mode": mode, "results": results}


@mcp.tool()
def verify_quote(quote: str, ticker: str) -> dict[str, Any]:
    """Checks that `quote` appears word-for-word in the company's stored
    10-K filings (whitespace and curly vs straight quotes ignored). Returns
    verified, a reason when it isn't, and every filing and item it appears
    in with an SEC link. Quotes must be 20-500 characters. Free: no model
    call.
    """
    with timed(logger, "mcp_tool_call", tool="verify_quote", ticker=ticker) as extra:
        with connection() as conn:
            result = verify_quote_in_filings(conn, quote, ticker)
        extra["verified"] = result["verified"]
        return result
