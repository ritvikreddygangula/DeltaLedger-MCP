# materiality-engine

A research/diligence copilot that ingests a public company's sequential SEC filings, detects and classifies material changes (new risk factors, MD&A shifts, litigation, accounting policy changes), and surfaces every finding with a source citation and a calibrated confidence score. You can also search the filings and get passages back, with every quote provable word-for-word against the 10-K.

**What this is not:** it does not make buy/sell/investment decisions. It surfaces and verifies *what changed and why it might matter*, with full traceability back to source text.

## Try it live

No setup needed to see it in action:

- **Frontend**: [materiality-engine.vercel.app](https://materiality-engine.vercel.app). Pick a ticker, see every finding with its tier, category, reasoning, confidence, and source excerpts from both filings. "Ask the filings" shows sample questions answered with verified citations, and "Check a quote" tells you whether a sentence is really in a company's 10-K.
- **MCP server**: point any MCP client at `https://materiality-engine-api.onrender.com/mcp`, or add it to Claude Code directly:
  ```bash
  claude mcp add --transport http materiality-engine https://materiality-engine-api.onrender.com/mcp
  ```
- **REST API**: `https://materiality-engine-api.onrender.com`
  ```
  GET /api/tickers                # the curated set of covered companies
  GET /api/reports/{ticker}       # both filings + every finding for that pair
  GET /api/findings/{finding_id}  # a single finding's full detail
  GET /api/verify?ticker=&quote=  # is this quote word-for-word in the company's 10-Ks? (free)
  GET /api/health                 # DB connectivity check
  ```

### MCP tools

| Tool | What it does |
|---|---|
| `list_tickers()` | Lists the curated tickers with cached materiality analysis available. |
| `get_materiality_report(ticker)` | Returns a ticker's two most recent 10-K filings plus every finding: category, materiality tier, reasoning, confidence, and source excerpts. |
| `get_finding_citation(finding_id)` | Returns a single finding's full detail (source citation, confidence, reasoning) by its id. |
| `search_filings(query, ticker?, item_key?, k?)` | Hybrid (meaning + keyword) search over the 10-K text. Returns passages with SEC links, not answers: your own model writes the answer. |
| `verify_quote(quote, ticker)` | Checks a quote is word-for-word in the company's filings and says where. Free: no model call. |

**Coverage is a curated set of about 10 companies, not a live "type any ticker" search.** Analyzing a new company makes real, billed LLM calls, so the set only grows through a manual step, never from a public request. Scaling coverage toward hundreds of companies while keeping per-company LLM cost minimal is an ongoing area of exploration, not a solved problem yet, candidates include pushing the diffing/caching approach further and running ingestion as a slow, cost-capped background process rather than an interactive one.

The API runs on Render's free tier, which sleeps after 15 idle minutes, so the first request after a quiet spell can take up to a minute to wake it.

## Architecture

```
SEC EDGAR ──> ingest_ticker ──> run_pipeline (align → classify → verify) ──┐
              (local CLI)         (local CLI, LLMs via OpenRouter)          │ writes
                                                                            ▼
                                                     Supabase Postgres (one database)
                                                                            │ reads
                                   FastAPI REST /api/*  +  MCP /mcp  <──────┘
                                   (one uvicorn app on Render)
                                            ▲
                       Vercel static frontend, MCP clients (Claude Code, ...)
```

### Cited search

```
sections ──> build_chunks ──> chunks table (2400-char passages, 500 overlap)
             (local CLI)       tsvector (keyword)  +  vector(1536) (meaning, pgvector)
                                        │
search_filings(query) ──> keyword rank + vector rank ──> reciprocal rank fusion ──> passages
verify_quote(quote)   ──> exact substring over normalized chunk text ──> verified + where
```

- **No server-side answers.** `search_filings` returns passages; the caller's own model (Claude, say) writes the answer and calls `verify_quote` on every sentence it quotes. The website's sample answers were generated once, offline, and every citation that failed the word-for-word check was dropped, along with any sentence it supported.
- **Why the overlap is 500.** Quotes are capped at 500 characters, the chunk overlap, which guarantees any accepted quote sits whole inside one chunk. `verify_quote` is then one `strpos` in SQL.
- **Hybrid search, one SQL statement.** Cosine distance (pgvector) and Postgres full-text rank, top 40 each, merged with 1/(60 + rank). No ANN index: a few thousand rows scan exactly in milliseconds.
- **Who pays for what:**

  | Action | Cost | Billed to |
  |---|---|---|
  | Building the chunks (once) | about $0.05 | the owner |
  | Visiting the website, clicking a sample question | $0 | nobody |
  | `verify_quote` / `/api/verify` | $0 (SQL only) | nobody |
  | `search_filings` | one query embedding, about $0.0000002, capped at 2000/day | the owner |
  | The answer written from the passages | the caller's model usage | the caller |

  Past the daily cap, or without an API key on the server, search falls back to keyword-only instead of failing.
- **Measured.** `RETRIEVAL_EVAL.md`: hit@5 and MRR for vector, keyword and hybrid search on 24 questions, half paraphrased so they share no words with the passage they need.

- **One database, no sync step.** The pipeline writes filings, sections, findings, its LLM cache, and a per-call cost ledger to Postgres. The API reads the same tables. Findings are append-only (every pipeline run is kept as an audit trail), and the API serves the latest run.
- **Read-only serving.** Public requests never trigger ingestion or LLM calls. Coverage only grows through the CLI scripts.
- **Locked down by default.** Supabase exposes every `public` table over its auto-generated REST API to anyone holding the project's anon key, so every table has row-level security enabled with no policies. The server connects as the table owner and bypasses RLS.
- **Model access through OpenRouter.** Classify and verify go through one provider layer (`src/llm/client.py`) on OpenRouter's OpenAI-compatible API, so trying another vendor's model is a model-id change, not a new SDK. Embeddings use the same client: OpenAI's `text-embedding-3-small` served through OpenRouter, so one key pays for everything.
- **Cost is measured, not estimated.** Every model call's model name (`openai/gpt-5.4-mini` for classify/verify, `text-embedding-3-small` for embeddings), tokens (including reasoning tokens) and the exact dollar cost OpenRouter reports go into an `llm_calls` table, tagged by run, stage and section. Failed calls are recorded too. `scripts/cost_report.py` shows where the money went, and the eval report has a cost-per-filing-pair column.
- **Why this stack.** It previously ran on AWS (Lambda + API Gateway via SAM, S3 + CloudFront, plus an S3 export step between the pipeline and the API). That was a lot of infrastructure for a read-only API over a few hundred rows. Supabase + Render + Vercel replaced it with three free-tier services and one source of truth. It also put the data in Postgres, which is where the pgvector search index for cited search now lives.

## Observability & CI

Every layer (pipeline stages, LLM calls, REST requests, MCP tool calls) logs structured JSON to stdout, visible and searchable in Render's log stream: per-stage latency, cache hit/miss counts, and real token usage and cost per LLM call. CI runs the full test suite, including integration tests against a real Postgres service container, plus dependency vulnerability scanning (`pip-audit`) and committed-secret scanning (`gitleaks`) on every push and pull request. A daily scheduled workflow pings `/api/health` (a real `SELECT 1`) so the free-tier database never pauses for inactivity.

## Running it yourself

```bash
uv sync
cp .env.example .env
```

Fill in your own `.env`:

- `OPENROUTER_API_KEY`: yours ([openrouter.ai/keys](https://openrouter.ai/keys)). The only model key needed: every LLM and embedding call bills to it.
- `EDGAR_USER_AGENT`: SEC EDGAR requires an identifying string on every request, e.g. `"Your Name your@email.com"`.
- `DATABASE_URL`: any Postgres. A free Supabase project works (use its **Session pooler** connection string), or a local one:
  ```bash
  docker run -d --name me-pg -e POSTGRES_PASSWORD=postgres -p 54329:5432 pgvector/pgvector:pg17
  # DATABASE_URL=postgresql://postgres:postgres@localhost:54329/postgres
  ```
  Tables are created automatically on first run.

Add a company:

```bash
uv run python -m scripts.ingest_ticker AAPL   # pulls the last 2 10-Ks from SEC EDGAR, free
uv run python -m scripts.run_pipeline AAPL    # runs the analysis, real billed LLM calls; prints its cost
uv run python -m scripts.cost_report          # recent runs and their cost; pass a run id for a per-section breakdown
uv run python -m scripts.build_chunks AAPL    # chunks + embeds its sections for search (only new text is embedded)
```

Cited search, once for the whole corpus:

```bash
uv run python -m scripts.backfill_sections    # free: parses section text for filings stored without it
uv run python -m scripts.build_chunks         # embeds every chunk, about $0.05 the first time
uv run python -m scripts.build_sample_answers # the website's sample answers, about $0.02
uv run python -m src.eval.retrieval_eval      # writes RETRIEVAL_EVAL.md
```

Serve it locally (REST at `http://localhost:8000/api/...`, MCP at `http://localhost:8000/mcp`):

```bash
uv run uvicorn src.api.app:app --port 8000
```

Run the test suite. No API key is needed, since every LLM call is mocked. The storage and API tests run against a real Postgres when `TEST_DATABASE_URL` points at a throwaway database (they drop and recreate its tables), and skip otherwise:

```bash
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:54329/postgres uv run pytest
```

## Deploying

- **Database:** create a Supabase project, enable the `vector` extension (Database → Extensions), and copy its Session pooler URI. The schema is applied by the first script run.
- **API:** Render → New → Blueprint → this repo. `render.yaml` defines the service, and Render prompts for `DATABASE_URL` and `OPENROUTER_API_KEY` (use a separate key with a small credit limit; it only embeds search queries).
- **Frontend:** Vercel → import this repo with Root Directory `frontend`, no build step. The backend URL is the `API_ORIGIN` constant in `frontend/index.html`.
