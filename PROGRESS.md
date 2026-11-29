# Progress

Cross-session tracker. Read this before starting new work in a fresh session.

## Part 0 — Boilerplate & Scaffolding

- [x] Repo skeleton (`src/*` packages, `tests/`, `infra/`, `.gitignore`)
- [x] Dependency setup (`uv init`, `pyproject.toml`, `uv.lock`, dev deps: pytest, ruff)
- [x] `.env.example` documenting required environment variables
- [x] `README.md` skeleton
- [x] `PROGRESS.md` initialized (this file)
- [x] Test scaffold (`tests/test_placeholder.py`, verified green via `uv run pytest`)
- [x] CI workflow placeholder (`.github/workflows/ci.yml`)

**Current sub-step:** none — Part 0 complete.

**Open decisions / blockers:** none.

## Part 1 — EDGAR Ingestion & Section Parsing (branch `part-1-edgar-ingestion`)

Scope decisions: storage is local SQLite for this Part (Postgres migration + embeddings deferred to Part 2); 10-K only (not 10-Q); `10-K/A` amendments excluded. User confirmed sticking with local SQLite over a cloud DB for now.

- [x] Dependencies (`requests`, `beautifulsoup4`, `lxml`, `python-dotenv`)
- [x] `FilingConnector` protocol + `FilingMetadata` (`src/connectors/base.py`)
- [x] EDGAR CIK resolution (`src/connectors/edgar.py`)
- [x] EDGAR recent-filings listing with pagination fallback
- [x] EDGAR document fetch
- [x] HTML section parser with ToC-vs-heading disambiguation (`src/connectors/section_parser.py`)
- [x] SQLite schema + write path (`src/storage/schema.py`, `src/storage/db.py`)
- [x] `scripts/ingest_ticker.py` wiring connector → parser → storage
- [x] Bookkeeping + delete superseded placeholder test
- [x] Live verification: `uv run python -m scripts.ingest_ticker AAPL` against real EDGAR data — both real 10-Ks (accession `0000320193-25-000079` filed 2025-10-31, `0000320193-24-000123` filed 2024-11-01) tagged with all 4 target sections and substantive body text, confirmed via direct SQLite query

**Current sub-step:** none — Part 1 complete, ready to merge.

**Open decisions / blockers:** none. Note: must run the script as `python -m scripts.ingest_ticker`, not `python scripts/ingest_ticker.py` directly — the latter doesn't put the repo root on `sys.path` so `import src...` fails.

## Part 2 — Postgres Storage & Embedding Pipeline (branch `part-2-embedding-pipeline`)

**Why this Part looks different from the original spec's sequencing:** the spec had deferred all AWS work to a later "Part 7," with Part 2 only needing "a" Postgres. When asked which Postgres provider, the user deliberately chose **AWS RDS** over lighter zero-setup options (Neon, Supabase) — meaning the AWS account/IAM/RDS-instance setup that was supposed to wait until Part 7 is happening now, just scoped to RDS only (not Lambda/Step Functions/etc., which are still genuinely Part 7). I can't create AWS accounts, IAM users, or RDS instances myself, so all of that is a manual step (see blockers below) — none of the code below needed to wait on it.

**What got built:**
- `src/storage/schema.py` and `src/storage/db.py` fully rewritten from SQLite (`sqlite3`) to Postgres (`psycopg[binary]` v3). Same five function names/signatures survive from Part 1 (`get_connection`, `init_db`, `upsert_filing`, `insert_sections`, `get_filing_sections`), plus one new one (`get_filings_for_ticker`) — so `scripts/ingest_ticker.py` needed zero changes. `upsert_filing` got simpler too: Postgres's `INSERT ... ON CONFLICT ... RETURNING id` collapsed Part 1's insert-then-separate-select into one round trip.
- `id` columns use `GENERATED ALWAYS AS IDENTITY` (modern Postgres idiom, not `SERIAL`); `fetched_at` is now a real `TIMESTAMPTZ` instead of an ISO string, since psycopg3 adapts Python `datetime` natively.
- New `src/embeddings/` package: `openai_client.get_embeddings()` (OpenAI `text-embedding-3-small`, defensively re-sorted by response index rather than trusting implicit ordering) and `similarity.cosine_similarity_matrix()` (scikit-learn). Verified the installed `openai` SDK's actual `embeddings.create()` signature by inspection before writing code against it, rather than assuming — the installed version is quite new (3.8.0).
- New `scripts/compare_sections.py`: pulls a ticker's two most recent ingested 10-Ks, embeds every section on both sides, and prints each older-filing section's best newer-filing match by cosine similarity — computing the *full* cross matrix rather than assuming sections pair up by matching `item_key`, since the point is previewing what the Part 3 Aligner agent needs even when section structure isn't identical across filings.

**Known trade-off (deliberate, not an oversight):** Part 1's storage tests ran against real SQLite `:memory:`, so they were genuine round-trip integration tests for free. Postgres has no equivalent, so `tests/storage/test_db.py` now uses stub connection/cursor objects (same DI pattern as the EDGAR connector tests) — they prove our SQL-building logic is right, not that Postgres actually accepts and executes it. That proof now lives entirely in the live verification below.

**Bug found and fixed during live verification:** `get_embeddings` crashed on real filing data with `openai.BadRequestError: maximum input length is 8192 tokens` — Item 1A (Risk Factors) and Item 8 (Financial Statements) sections routinely run 60K+ characters, well past the embedding model's per-input limit. Fixed by adding `tiktoken` (OpenAI's own tokenizer) to truncate each section to a safe token count before sending it (`src/embeddings/openai_client.py`). This loses the tail of very long sections for *this* similarity-preview pipeline specifically — acceptable here since the later LLM classifier agents (Part 4/5) will read full section text directly, not through an embedding.

**RDS setup saga (worth remembering if this ever needs debugging again):** getting a real, reachable RDS instance took several rounds — (1) a `.env` connection string with the literal `<placeholder>` angle brackets left in from copy-pasting instructions, (2) a security group with only the default self-referencing rule (source = the SG's own ID), which allows AWS resources to talk to each other but nothing external — had to add an explicit PostgreSQL/5432 rule with an actual source IP, (3) "Publicly accessible" not set, which meant the endpoint resolved to a private `172.x` VPC-internal address from outside AWS, (4) after rebuilding AWS from scratch with a new IAM user + new RDS instance, connections hung even with the security group wide open to `0.0.0.0/0` on two different networks (university wifi and a phone hotspot) — the actual cause turned out to be much simpler: the **`materiality` database itself was never created**, because the "Initial database name" field wasn't set this time during RDS creation. Fixed by connecting with `psql` directly and running `CREATE DATABASE materiality;`. Lesson: a bare TCP-level hang can look identical to several unrelated problems (routing, security groups, local firewalls) — `psql` connecting directly, bypassing the app entirely, was the diagnostic that actually cut through it.

- [x] Dependencies (`psycopg[binary]`, `openai`, `scikit-learn`, `numpy`, `tiktoken`) + `DATABASE_URL` added to `.env.example`
- [x] Schema ported to Postgres DDL
- [x] `db.py` rewritten for psycopg3
- [x] Storage tests rewritten with stubs
- [x] `src/embeddings/openai_client.py` + stub-based tests (including token-truncation tests)
- [x] `src/embeddings/similarity.py` + pure-math tests
- [x] `scripts/compare_sections.py`
- [x] Bookkeeping
- [x] Live verification — both real commands run successfully against the live AWS RDS instance and real OpenAI API:
  - `ingest_ticker AAPL`: both real 10-Ks (`0000320193-25-000079` filed 2025-10-31, `0000320193-24-000123` filed 2024-11-01) ingested into Postgres, all 4 sections tagged on each
  - `compare_sections AAPL`: every section correctly matched to its same-`item_key` counterpart across the two filings, with high similarity scores as expected for one-year-apart filings from the same company — Item 1A: 0.9651, Item 3: 0.9872, Item 7: 0.9842, Item 8: 0.9725

**Current sub-step:** none — Part 2 complete, ready to merge.

**Open decisions / blockers:** none.

## Part 3 — Aligner Agent (branch `part-3-aligner-agent`)

**What this Part actually adds over Part 2:** Part 2's `compare_sections.py` did an ad-hoc comparison — each older-filing section independently picked whichever newer-filing section scored highest against it. That's not a real alignment: nothing stopped two older sections from both claiming the same best-scoring newer section, and nothing ever said "this section is genuinely new" or "this one disappeared." Part 3 replaces that with a proper one-to-one assignment (`scipy.optimize.linear_sum_assignment`, the Hungarian algorithm) that finds the single pairing maximizing total similarity across *all* sections at once, then gates each pairing through a similarity threshold so a forced-but-bad pairing becomes explicit "removed" + "new" findings instead of a false match. `tests/agents/test_aligner.py` has a concrete constructed case proving this matters: two older sections both score highest against the same newer section (1.0 and 0.8), so naive argmax would double-claim it — the optimal assignment instead separates them (1.0 and 0.6) since that's the pairing that maximizes total similarity.

**LangGraph decision:** set up now, not deferred to Part 4, even though there's only one real node (`align`) — `src/agents/state.py` defines one flat `PipelineState` schema (not per-Part subclasses) with `NotRequired` placeholder fields for Part 4's `classifications` and Part 5's `verified_findings`, so those Parts add a node + a field without ever touching this Part's code. Verified LangGraph's actual current API (1.2.11) before building against it rather than assuming: `TypedDict` state, `START`/`END` sentinel edges (not the older `set_entry_point`), node functions returning partial-state-update dicts.

**Threshold is a judgment call, not a calibrated value:** `DEFAULT_MATCH_THRESHOLD = 0.75` in `src/agents/aligner.py`. Part 2's live run showed genuine same-company year-over-year matches scoring 0.96-0.99 — that's the only real data point available. 0.75 leaves headroom below that for legitimately-matched-but-reworded sections while still rejecting a forced pairing between unrelated ones, but SEC filings share a lot of generic boilerplate/legal language that could score misleadingly high on cosine similarity — this needs revisiting once Part 6's eval harness has real cross-company or renamed-section data to tune against. Kept as a function parameter specifically so that recalibration is a one-line change, not a rewrite.

- [x] Dependencies (`langgraph`, `scipy`)
- [x] `align_sections` core function + `SectionAlignment` (`src/agents/aligner.py`)
- [x] Aligner tests including the Hungarian-vs-argmax proof (`tests/agents/test_aligner.py`)
- [x] Shared `PipelineState` schema (`src/agents/state.py`)
- [x] LangGraph wiring with injectable embedding function (`src/agents/graph.py`)
- [x] Graph tests with a fake embed function, no real API calls (`tests/agents/test_graph.py`)
- [x] `scripts/align_filing.py`; deleted superseded `scripts/compare_sections.py`; updated README
- [x] Bookkeeping
- [x] Live verification: `uv run python -m scripts.align_filing AAPL` against real Postgres + OpenAI — all 4 sections came back MATCHED (Item 1A: 0.9651, Item 3: 0.9872, Item 7: 0.9842, Item 8: 0.9725), zero spurious NEW/REMOVED noise. Scores are identical to Part 2's naive `compare_sections.py` output, which is expected and not a red flag: AAPL's filings are the "easy case" (4 sections per side, cleanly one-to-one, no ambiguity), so the naive and optimal-assignment approaches necessarily agree here. The Hungarian algorithm's actual value only shows up when sections compete for the same match or structure changes across filings — that behavior is proven by `test_optimal_assignment_beats_naive_per_row_argmax` instead, since no real filing pair with that kind of ambiguity exists in this project's test data yet.

**Current sub-step:** none — Part 3 complete, ready to merge.

**Open decisions / blockers:** none.

## Part 4 — Materiality Classifier Agent (branch `part-4-materiality-classifier`)

**What this Part adds:** the first LLM reasoning in the pipeline — everything before this (embeddings, cosine similarity, Hungarian assignment) was pure math. Given the Aligner's `alignments`, the classifier reads the actual section text and decides *what* changed and *how much it matters*, producing structured `Finding`s (category, tier, reasoning, verbatim excerpts) instead of just a similarity score.

**Model choice was verified empirically, not assumed** — training knowledge about OpenAI model names goes stale fast, so before designing anything a few real (tiny-cost, ~$0.001 total) API calls were made against the project's real account: `client.models.list()` to see what's actually available, then live test calls exercising the exact structured-output shape being designed around. Landed on **`gpt-5.4-mini`** ($0.75/1M input, $4.50/1M output tokens) — a full 4-section filing-pair classification run costs roughly $0.10-$0.20, trivial against the project's "tens of dollars total" budget. Also confirmed live: `client.responses.parse(text_format=SomePydanticModel)` is the SDK's current designated structured-output path (not the older `chat.completions.parse`, which still works but is documented as legacy), `reasoning` takes a dict (`{"effort": "low"}`) not a flat string param, and `response.output_parsed` can genuinely be `None` on a refusal — `classify_alignment` guards this by returning `[]` rather than crashing.

**No truncation needed here, unlike Part 2** — worth stating explicitly since it'd be easy to assume the same 8192-token embedding cap applies. `gpt-5.4-mini` has a 272K-input-token context window; the worst case (a "matched" pair sending both full older and newer section text) is ~40K tokens, about 15% of the cap.

**Zero findings is a valid, expected output**, not an error case — a "matched" pair with only trivial rewording should produce nothing, not a forced "no material change" finding. This keeps `classifications` independent in length from `alignments`, consistent with how `align_sections` already produces variable-length output relative to its own input. The prompt explicitly tells the model not to invent a finding just to have something to report.

**Pydantic is only at the API boundary.** `responses.parse` requires a real `pydantic.BaseModel`, but results convert immediately into the plain frozen `Finding` dataclass — the rest of the codebase never imports `pydantic`, matching the existing dataclass convention from `aligner.py`/`section_parser.py`.

**Bug caught before it shipped:** wiring the `classify` node into `build_graph`'s default parameters would have made the three pre-existing graph tests from Part 3 silently start making real OpenAI calls, since they didn't override `classify_fn`. Caught and fixed (all graph tests now explicitly inject a fake `classify_fn`) before ever running the full suite with the new wiring in place — worth remembering as a general hazard: extending a function's default behavior can make old tests that relied on the old default start doing something new without any code change to the tests themselves.

- [x] Dependencies (`pydantic` promoted from transitive to explicit)
- [x] `Finding` model + `classify_alignment` (`src/agents/classifier.py`)
- [x] Classifier tests with a stubbed OpenAI client (`tests/agents/test_classifier.py`)
- [x] `PipelineState.classifications` typed as `list[Finding]` (was `list[dict]`, an inconsistency left over from Part 3)
- [x] `classify` node wired into the graph (`align -> classify -> END`)
- [x] Graph tests extended for the new node; fixed the silent-real-API-call bug above
- [x] `scripts/classify_filing.py`; deleted superseded `scripts/align_filing.py`; updated README
- [x] Bookkeeping
- [x] Live verification: `uv run python -m scripts.classify_filing AAPL` against real Postgres + OpenAI — all 4 sections MATCHED (same scores as Part 3), and the classifier produced **18 material findings**, correctly tiered and citing real, specific events: the EU's €500M DMA fine and cease-and-desist order (Item 3, HIGH), the California District Court finding Apple in violation of the Epic injunction and referring it for possible criminal contempt (Item 3, HIGH), new tariff/Section 232 risk language (Item 1A and Item 7, HIGH), the Google antitrust remedies threatening search-revenue licensing (Item 1A, HIGH), the State Aid Decision's resolution and tax impact (Item 8, HIGH), two new FASB accounting standard adoptions (Item 7/8, MEDIUM), and several lower-tier balance-sheet/disclosure changes (debt issuance, lease liabilities, receivables concentration). Every excerpt read as genuine verbatim filing language, not paraphrase, exactly as the prompt instructed. This is a strong, encouraging result for the project's core "verification/eval layer" pitch — full output saved for reference if needed later.

**Connectivity note (not a code issue):** hit the same RDS timeout symptom as Part 2's original setup saga, twice, both times traced to the security group's IP-based rule going stale (the user's public IP changed) rather than anything wrong with the code or schema. Also: earlier in this project a sandboxed environment was concluded to categorically block outbound port 5432 (based on a test against an unrelated host) — that conclusion turned out not to hold on a later attempt from the same environment, so that claim should be treated as circumstantial, not a reliable fact about the environment going forward.

**Current sub-step:** none — Part 4 complete, ready to merge.

**Open decisions / blockers:** none.

## Part 5 — Verifier/Critic Agent + Audit Trail (branch `part5-verifier-agent`)

**What this Part adds:** a governance layer that re-checks every classifier finding instead of trusting it outright — the spec calls this the single most defensible design choice in the whole project. Two layers: (1) a free, deterministic check that each cited excerpt is actually a verbatim substring of the source text — a hallucinated quote fails here and never reaches the LLM at all; (2) for excerpts that check out, a second, deliberately skeptical LLM call judges whether the excerpt actually *supports* the claimed category/tier, producing a confidence score and an independent tier assessment. Also adds the audit trail: every finding — classifier's claim and verifier's re-check — persisted to a new Postgres `findings` table with full provenance (which model/prompt version produced each half, when).

**A live-tested prompt bug worth remembering:** the first version of the verifier's system prompt asked for "confidence" without specifying confidence in *what*. Empirically, the model interpreted this as confidence in its own re-assessment — so an overclaimed finding that got correctly downgraded still came back with confidence=0.98 (the model was very sure about the downgrade), which is useless for Part 6's planned calibration check ("do high-confidence findings hold up more often?"). Fixing the prompt to explicitly say confidence measures support for the *original* claim (0.0 = original claim baseless, 1.0 = original claim fully correct), independent of how certain the verifier is about its own downgrade decision, fixed it immediately: the same overclaimed case then scored 0.12, a well-supported case scored 0.79. Caught via a few cents of live test calls before writing any code against the ambiguous version — the same "verify before committing" practice that caught Part 4's model/API assumptions.

**`Finding.item_key` cannot be used to re-match a finding to its originating alignment.** Traced a real collision: when a Hungarian-forced pairing falls below threshold, the older section becomes a `"removed"` alignment and the newer section becomes a separate `"new"` alignment — both can carry the *same* `item_key` in one run. Fixed by having the classify node emit `classified_pairs: list[tuple[SectionAlignment, Finding]]` alongside the existing flat `classifications` list, so the verify node never needs to re-derive the relationship. Proven with a dedicated test (`test_classified_pairs_correlates_finding_to_correct_alignment_when_item_keys_collide`) using two same-`item_key` alignments with distinguishable content, not just asserted by reasoning about it.

**Same silent-real-API-call hazard as Part 4, pre-empted this time instead of discovered after the fact.** Every `build_graph(...)` call in `test_graph.py` — including the six pre-existing ones from Parts 3-4 — needed an explicit no-op `verify_fn` the moment `verify_fn` started defaulting to the real `verify_finding`. Fixed before ever running the suite with the new wiring in place, not after.

**The audit table is append-only, never upsert** — unlike `upsert_filing` (a filing is an immutable external document, safe to dedup), a findings row is evidence from one specific run with one specific model/prompt version; overwriting on rerun would destroy the audit trail this table exists to build. Locked in with a regression test asserting `insert_findings` never issues a `DELETE`.

**Script evolution:** `scripts/classify_filing.py` → `scripts/run_pipeline.py` — a bigger naming jump than the mechanical per-stage renames before it (`compare_sections` → `align_filing` → `classify_filing`), because the actual role changed: this is the first script that persists its own output rather than just printing a diagnostic. It's the closest thing to a production entry point this project has right now.

- [x] Empirical model check for the verifier's schema + prompt wording (see the confidence-calibration bug above)
- [x] `PROMPT_VERSION` constant added to `classifier.py` (additive only)
- [x] `VerifiedFinding` + two-layer `verify_finding` (`src/agents/verifier.py`)
- [x] Verifier tests including the zero-LLM-calls-on-hallucination proof (`tests/agents/test_verifier.py`)
- [x] `findings` table (`src/storage/schema.py`)
- [x] `insert_findings` write path (`src/storage/db.py`)
- [x] Storage tests including the append-only regression guard
- [x] State + graph wiring: `classified_pairs`, `verified_findings` typed correctly, `align -> classify -> verify -> END`
- [x] Graph tests extended; every pre-existing `build_graph()` call audited for the silent-real-API-call hazard
- [x] `scripts/run_pipeline.py`; deleted superseded `scripts/classify_filing.py`; updated README
- [x] Bookkeeping
- [x] Live verification: `uv run python -m scripts.run_pipeline AAPL` against real Postgres + OpenAI — all 4 sections MATCHED (same scores as Parts 3-4), 16-19 findings per run persisted to the `findings` table (count varies slightly run-to-run since the LLM's exact output isn't deterministic). The two-layer design caught real problems, not just theoretical ones: multiple runs each had 1-2 findings correctly hard-failed at `confidence=0.00, excerpt_verified=False` for citing text that wasn't actually verbatim in the source, and several legitimate tier downgrades with well-reasoned justification (e.g. a claimed "$4.5B debt increase" downgraded after the verifier noticed total term debt principal actually *fell* from $97.3B to $91.3B; the EU DMA fine downgraded HIGH->MEDIUM because "this is regulatory enforcement, not classic litigation"). First `init_db` bug found live: `run_pipeline.py` never called `init_db(conn)`, so the new `findings` table didn't exist on the first live attempt (`psycopg.errors.UndefinedTable`) — `ingest_ticker.py` calls it, this script didn't; fixed by adding the same call (idempotent, `CREATE TABLE IF NOT EXISTS`).
- [x] Performance: classify/verify nodes parallelized with a `ThreadPoolExecutor` (`MAX_WORKERS=8` in `src/agents/graph.py`) after live runs were taking ~80-90s sequentially for ~20 independent LLM calls. Verified with `superpowers:systematic-debugging` rather than assumed: an isolated diagnostic (identical real API calls) showed 9.21s sequential vs. 3.42s concurrent for 4 calls, and a real full-pipeline run afterward measured 36.66s (down from ~80-90s) — roughly a 2.2-2.5x real speedup, not just a theoretical one. Matters most for Part 6, which will run this same pipeline repeatedly against a golden set.

**Current sub-step:** none — Part 5 complete, merged to `main`.

**Open decisions / blockers:** none.

## Part 6 — Eval Harness (branch `part6-eval-harness`)

**What this Part adds:** the piece the spec calls non-optional, not a nice-to-have tacked on at the end — without it, "confidence score" is just a number an LLM made up. Built a hand-verified golden set (6 real filing pairs across AAPL, LYV, MGM, PG, SBUX, NKE — smaller than the spec's suggested 15-25, an explicit, documented tradeoff of a smaller honestly-labeled set over a larger rushed one), scored the pipeline's real output against it (section-level binary precision/recall, not exact category matching — v1 scope decision), added a confidence-calibration check (do true positives score higher than false positives, on average), wired a CI job that runs the real pipeline against cached filing-text fixtures (needs `OPENAI_API_KEY` as a GitHub secret — still pending on your end), and produced `EVAL_REPORT.md`.

**Two dropped golden-set candidates, kept as documented limitations rather than silently avoided:** Wells Fargo's 10-K incorporates all four target sections by reference to a separate exhibit the EDGAR connector doesn't fetch — nothing to evaluate. Costco's section parser grabbed the wrong "Item 8" span (the Exhibits list, not the real financial statements) — a genuine parsing edge case for that filing's structure, not a materiality-judgment issue.

**Bug #1, found live:** the first real eval run crashed — `classify_alignment` had no exception handling around its `responses.parse()` call, and the SDK can raise a validation error (not just return `output_parsed=None`) when the model's JSON output is truncated mid-string. `verify_finding` already guarded this from Part 5; `classify_alignment` never got the same treatment. Fixed with a matching try/except, backed by a regression test reproducing the exact failure.

**Bug #2, much bigger, found via a real cost complaint:** a full eval run showed a suspicious pattern — one company (MGM) went from 3-for-3 correct findings (in the CI test run) to 0-for-3 (in a report-generation run) with no code changes in between. Investigated with `superpowers:systematic-debugging` rather than assumed: re-ran MGM's exact 3 sections in isolation and got all the right findings back immediately, proving the earlier failure was a transient issue (very likely a rate limit under concurrent load) that got silently swallowed by `verify_finding`'s broad `except Exception: return None`-style fallback — the same class of bug as #1, but masking real, recoverable failures as "nothing material happened" instead of retrying. Root-caused further: `verify_finding` was also resending a section's *entire* body text (some sections run 60,000-140,000+ characters) once per individual finding rather than once per section — if a section had 5 findings, that huge block of text got sent 5 separate times. Fixed both at once: a shared retry helper (`src/agents/_llm_utils.py`, using `tenacity`, 3 attempts with backoff before degrading) used by both `classifier.py` and `verifier.py`, and `verify_finding` → `verify_findings_for_alignment`, now batching every finding for one alignment into a single LLM call (mirrors how `classify_alignment` already batches per section). `graph.py`'s verify node now groups findings by alignment *object identity* (`id()`) before calling verify — `SectionAlignment` holds dicts, which aren't hashable, so grouping by value equality wasn't an option.

**A real token-cost lesson, worth remembering.** Debugging bug #2 and re-running the eval to get post-fix numbers meant two full 6-company live runs plus roughly 9 individual diagnostic re-checks in one extended session — real, meaningful cost, called out directly when raised. The process mistake: iterating "fix one thing, rerun the whole 6-company set, find another issue, fix, rerun everything" instead of batching an investigation before re-running. Going forward: gather all suspected issues via targeted single-section checks first, apply every correction, then run the full set once — not after each individual fix.

**Ground-truth curation errors, discovered by taking high-confidence "false positives" seriously instead of dismissing them as model overclaiming.** The first full post-fix run showed 5 findings the golden set had labeled "no finding expected," each with high confidence (0.89-0.98). Rather than writing these off as calibration noise, each was individually re-investigated by reading the actual excerpt and reasoning. Four turned out to be real events the original ground truth missed entirely, because that ground truth was curated via *targeted keyword search* (checking for a few pre-selected terms) rather than a genuinely exhaustive read of every section:
- **NKE Item 1A**: a real S&P credit rating downgrade in July 2025 — missed because the original check only looked for tariff-mention counts.
- **NKE Item 8**: unrecognized tax benefits increased from $990M to $1,026M, with the 12-month reasonably-possible-decrease widening from $35M to $249M — missed because the original check only looked for restructuring/severance keywords.
- **SBUX Item 8**: a real $4.0 billion share repurchase resumption — missed by a targeted scan that found nothing.
- **SBUX Item 1A**: the same "Reinvention Plan" restructuring already correctly credited under Item 7 also appears in the risk factors with a real impairment charge — missed because the original check only looked for inflation/labor/wage/union keywords.
- **LYV Item 7** (found in a later run): a genuine restatement of 2022-2024 financial results, an Astroworld-litigation contingency that reduced 2024 operating income, a tax valuation-allowance release, and new financing activity — missed because the original check only looked for DOJ/antitrust keywords in that section.

All five were corrected in the golden-set fixtures. Only one flagged disagreement (**PG Item 8**, a single sentence adding "Russia-Ukraine War" to routine goodwill-impairment boilerplate) was judged genuinely borderline rather than a clear miss, and was left as a negative case. This whole episode is arguably the best validation this project has produced of its own core premise: a confidence score that disagreed with hand-labeled ground truth turned out, on inspection, to be correctly flagging real events the ground truth's shortcut methodology had missed — exactly the kind of thing a verification layer is supposed to catch. It's also a concrete lesson for any future golden-set expansion: keyword-based spot-checking is not a reliable substitute for a full read, especially on large sections.

**Final numbers** (from the run after the NKE/SBUX corrections, `EVAL_REPORT.md`): **Precision 89%, Recall 100%** (TP=17, FP=2, FN=0, TN=5), confidence calibration TP=0.95 vs FP=0.94 (still flat, largely because most of what looked like miscalibration turned out to be curation error — with the underlying findings now corrected, the *true* current numbers would likely score even higher, since LYV's Item 7 fix happened after this run and was not re-scored to avoid a third full live run in one session; the committed report and golden set are consciously left one correction apart rather than spending more real tokens purely for consistency).

- [x] Eval marker + pyproject.toml config keeping eval calls out of the default suite
- [x] Scoring module (`src/eval/scoring.py`) + pure-math tests
- [x] Golden set data model + JSON loader (`src/eval/golden_set.py`)
- [x] 6 curated, hand-reviewed golden-set cases (`tests/fixtures/eval_golden_set/*.json`)
- [x] Eval runner + markdown report generator (`src/eval/run_eval.py`)
- [x] Eval CI test with threshold-based soft-fail (`tests/eval/test_golden_set_eval.py`)
- [x] CI workflow extended with a real-API `eval` job
- [x] Bug #1 fixed: `classify_alignment` crash on truncated LLM output
- [x] Bug #2 fixed: retry logic (`_llm_utils.py`) + batched verification (`verify_findings_for_alignment`)
- [x] 5 ground-truth curation errors found and corrected (NKE ×2, SBUX ×2, LYV ×1)
- [x] `EVAL_REPORT.md` committed with real, final(-ish) numbers
- [x] Bookkeeping (this update)

**Current sub-step:** none — Part 6 complete, ready to merge.

**Open decisions / blockers:** `OPENAI_API_KEY` still needs to be added as a GitHub Actions repository secret before the CI `eval` job can actually run (Settings → Secrets and variables → Actions) — the code is in place, this is the same manual step the original spec anticipated for this Part.

## Part 7 — Ship It (branch `part7-ship-aws`)

**What this Part adds:** a live, shareable version of everything Parts 1-6 built — a read-only REST API and an MCP server (both thin wrappers over the same query functions, per the spec's own framing), deployed to AWS Lambda behind API Gateway via SAM. Deliberately scoped down from the original spec: no Step Functions, no SQS, no DynamoDB — the pipeline already self-orchestrates (LangGraph + Part 6's retry logic), and the deployed API only serves already-cached Postgres results for the 6 curated tickers, never triggers a live pipeline run from a public request. Expanding the curated set stays a manual CLI-script action, not an API capability.

**A real data gap found before it shipped: `findings` had accumulated 100 rows for AAPL, not ~17.** Hitting the deployed API for the first time (the first time anything ever read this table through a "what would a real consumer see" lens) surfaced this immediately. Traced with `superpowers:systematic-debugging`: `insert_findings` is deliberately append-only (its own docstring: "a findings row is evidence from one specific run... overwriting on rerun would destroy the audit trail this table exists to build"), and AAPL alone had been run through `run_pipeline.py` 5 separate times across Parts 5-6's manual testing (17+19+19+29+16 = 100 rows, all identical `gpt-5.4-mini`/prompt-`v1`, confirmed via a `date_trunc('minute', created_at)` grouping query — genuine duplicates, not evolving output). Rather than break the intentional audit trail, the fix stayed at the query layer: `get_findings_for_filing_pair` now selects only the rows within 10 seconds of `MAX(created_at)` for a filing pair (one run's `insert_findings` call is a single batch `INSERT`, so real-run rows land within microseconds of each other; separate runs are reliably minutes apart — confirmed against live data before picking the window). Every historical run stays queryable directly in Postgres; the API just stops stacking all of them together.

**Two more bugs found only by deploying for real, neither one catchable locally — the clearest evidence yet that "tests pass" and "works in production" are different claims.**

- **Bug: Lambda cold start crashed with `ModuleNotFoundError: No module named 'openai'`.** Root cause: `src/storage/db.py` eagerly imported `VerifiedFinding` (from `agents/verifier.py`), `FilingMetadata`, and `TaggedSection` — all pipeline-only types — purely for type hints on pipeline-only functions (`insert_findings`, `upsert_filing`, `insert_sections`). The API layer only calls the read functions in this same file, but Python imports a module all at once; this never broke locally because `uv sync`'s default groups install the full "pipeline" dependency group there. Fixed by moving those three imports under `if TYPE_CHECKING:` with `from __future__ import annotations` — confirmed the fix by installing *only* `infra/requirements.txt` into a scratch directory and importing `src.api.lambda_handler` directly before ever redeploying.
- **Bug: the API worked on a Lambda's first invocation, then 500'd on every request after it on the same warm container.** Root cause, traced via real CloudWatch logs (`aws logs get-log-events`), not guessed: Mangum's `lifespan="auto"` re-runs the full ASGI lifespan startup/shutdown protocol on *every single invocation*, but `mcp`'s `StreamableHTTPSessionManager.run()` can only be entered once per instance, ever — confirmed by reading the MCP SDK's own source. Mangum does reuse one event loop across warm invocations (set up once in `Mangum.__init__`, not per `__call__` — confirmed by reading `mangum/adapter.py`), so the fix was to stop relying on the ASGI lifespan protocol for the Lambda path entirely: `handler()` now lazily enters the session manager exactly once, on that same shared loop, on the first real invocation, then constructs `Mangum(app, lifespan="off")` so Mangum never touches lifespan again. Local uvicorn testing still uses the original `lifespan=` callback unchanged (uvicorn owns one event loop for the whole process and calls it exactly once already — that path was never broken). A first version of this fix still crashed one request later with `RuntimeError: Task group is not initialized` — the session manager's context-manager object was constructed inline and never assigned to a variable, so it was garbage-collected right after `__aenter__()` returned, tearing down the very task group it had just set up; fixed by holding a persistent module-level reference to it. The regression test for this (`tests/api/test_lambda_handler.py`) deliberately calls the real `handler()` function multiple times with fabricated API-Gateway-v2 events, rather than `TestClient(app)` — `TestClient` exercises uvicorn-style once-per-process lifespan semantics and would never have caught this class of bug, which is exactly why the original version of this test didn't.
- **Bug: every real request to the deployed MCP endpoint got rejected with `421 Invalid Host header`, including from the official `mcp.Client`.** Root cause: `streamable_http_app()`'s DNS-rebinding protection defaults to a restrictive `allowed_hosts` (`127.0.0.1:*`, `localhost:*`, `[::1]:*`) whenever `host` isn't overridden from its own default of `"127.0.0.1"` — fine for local testing (and for the earlier Lambda regression test above, which deliberately sent a `localhost:8000` Host header to dodge exactly this), but it rejects API Gateway's real hostname unconditionally. Fixed with `TransportSecuritySettings(enable_dns_rebinding_protection=False)`, on the same reasoning already applied to opening the RDS security group to `0.0.0.0/0`: this is a browser-focused mitigation, and the server is deliberately public, read-only, and serving public SEC filing analysis — protecting nothing extra here, while hardcoding today's CloudFormation-generated hostname into `allowed_hosts` would just break on the next stack recreation.

**Packaging decision, made with real numbers instead of guessing:** a naive `uv export` for the Lambda pulled in `scipy`/`scikit-learn`/`numpy`/`openai`/`tiktoken`/`langgraph` — none of it imported by `src/api/*`, all of it dead weight there — producing a 228MB unzipped package, dangerously close to Lambda's 250MB ceiling (measured directly: `uv pip install --target` into a scratch directory, not estimated from `.venv` size). Fixed by splitting `pyproject.toml` into API-only main dependencies (`fastapi`, `mangum`, `mcp`, `psycopg[binary]`, `pydantic`) plus a new `pipeline` dependency group for everything the offline ingestion pipeline needs; `[tool.uv] default-groups = ["dev", "pipeline"]` keeps local dev installing everything as before. `infra/requirements.txt` (via `uv export --no-group pipeline`) dropped to 46MB.

**A related, real "why do we need Docker" question led to dropping Docker as a deploy dependency entirely.** `sam build --use-container` exists because `psycopg[binary]` ships a compiled C extension that must match Lambda's Amazon Linux runtime, not the local macOS/arm64 dev machine — but psycopg-binary (and pydantic-core, rpds-py) already publish prebuilt `manylinux` wheels on PyPI. Confirmed empirically: `pip install --platform manylinux2014_x86_64 --only-binary=:all: --python-version 3.12 --implementation cp` downloads real Linux ELF binaries (checked with `file`) from a plain macOS host, no container involved. The build `Makefile` uses this directly; `sam build` (no `--use-container`) and the real deploy both confirmed this works end to end.

**Two manual account-level steps hit and resolved during this Part**, consistent with the standing rule that the agent stops and states what's needed rather than attempting them: the `materiality-engine-dev` IAM user initially lacked `cloudformation:CreateChangeSet` and other permissions needed for a SAM deploy — resolved by attaching `AdministratorAccess` (a personal dev-only AWS account, not shared/production) — and the RDS security group needed widening to `0.0.0.0/0` on 5432 with `sslmode=require` enforced on `DATABASE_URL`, the same non-VPC-Lambda tradeoff confirmed with the user back when this Part was scoped.

**Real live verification, not assumed:** deployed via `sam deploy` to `https://hev6qqrvhg.execute-api.us-east-2.amazonaws.com`. `/api/tickers`, `/api/reports/{ticker}` (both found and 404 cases), and `/api/findings/{id}` all hit directly with `curl` — 5 consecutive requests against the same warm container to specifically confirm the lifespan bug's fix, not just a single lucky request. A real `mcp.Client` from a separate process ran a full `list_tools` → `list_tickers` (×3) → `get_materiality_report` → `get_finding_citation` → not-found-ticker round trip against the live URL.

- [x] Dependencies: `fastapi`, `mangum`, `mcp` added; `mcp` v2 API re-verified empirically (no `FastMCP`, `stateless_http` moved to `.streamable_http_app()`, `mcp.session_manager` lazy-initialized after that call)
- [x] `get_findings_for_filing_pair` (`src/storage/db.py`) + test
- [x] Query layer (`src/api/queries.py`) — "curated" = "whatever's already been ingested," no separate allowlist
- [x] REST layer (`src/api/rest.py`): `GET /tickers`, `GET /reports/{ticker}`, `GET /findings/{finding_id}`
- [x] MCP layer (`src/api/mcp_server.py`): `list_tickers`, `get_materiality_report`, `get_finding_citation`, using `ToolError` (not a bare exception) so not-found messages survive to the client
- [x] Combined Lambda handler (`src/api/lambda_handler.py`) — REST mounted at `/api`, MCP mounted at `/` (its own `streamable_http_app()` already registers `/mcp` internally; mounting it at `/mcp` too would have doubled up into an unreachable `/mcp/mcp`, caught before ever deploying)
- [x] `.env.example` cleanup — trimmed the stale Step Functions/SQS reference now permanently ruled out
- [x] `pyproject.toml` dependency-group split (API vs. `pipeline`), `infra/requirements.txt`, `infra/template.yaml` (SAM, one `AWS::Serverless::Function` + implicit `HttpApi`), root `Makefile` (`BuildMethod: makefile`, manylinux wheels, no Docker), `scripts/deploy.sh`
- [x] RDS security group widened to `0.0.0.0/0` on 5432; `sslmode=require` confirmed on `DATABASE_URL` (your action)
- [x] Local testing: `uvicorn src.api.lambda_handler:app` against real RDS — both REST routes and a real MCP `initialize` round trip
- [x] Duplicate-findings bug found and fixed (query-layer "latest run only" filter, audit trail preserved)
- [x] Real deploy via `sam deploy`; IAM permissions gap hit and resolved (`AdministratorAccess`)
- [x] Lambda cold-start `ModuleNotFoundError` found and fixed (`TYPE_CHECKING` guard in `db.py`)
- [x] Per-invocation lifespan/session-manager crash found and fixed (lazy single-entry `handler()`, `lifespan="off"`); regression test exercises the real `handler()` entry point across multiple invocations, not `TestClient`
- [x] DNS-rebinding `421 Invalid Host header` found and fixed (`enable_dns_rebinding_protection=False`)
- [x] Full live re-verification after both fixes: REST (multiple consecutive requests), MCP (`mcp.Client` against the real deployed URL, including the not-found error path)

**CORS added once the frontend needed it, verified rather than assumed.** The frontend (CloudFront) and the API (API Gateway) are different origins, so every browser `fetch()` call needs `Access-Control-Allow-Origin` or it's silently blocked client-side regardless of what the server returns. Added `CORSMiddleware` to `rest.py` with `allow_origins=["*"]` — wide open on purpose, same reasoning as opening the RDS security group and disabling MCP's DNS-rebinding protection: every route here is an unauthenticated public GET with no cookies or session state, so there's no credential a hostile origin could ride on. Confirmed with a real cross-origin header check against the live deployed API before wiring the frontend against it, not assumed from reading the middleware's docs.

**Frontend: a single static `frontend/index.html`, vanilla JS, no build step, no framework** — matches this project's minimal-tooling approach throughout. Ticker dropdown populated from `/api/tickers` (the curated set, not free text, per this Part's original scope decision), selecting a ticker fetches `/api/reports/{ticker}` and renders each finding's tier, category, reasoning, confidence, and both source excerpts. Field names were cross-checked against a real live API response before writing the render functions (not guessed from the Pydantic models), and the actual templating logic was dry-run in Node against real AAPL data pulled from the live API — this incidentally produced a good sanity check of the two-layer verifier design from Part 5: the first AAPL finding renders as low-tier/0% confidence because the verifier hard-failed it (`excerpt_verified: false`) after the classifier had called it high-tier, and the frontend correctly prioritizes `final_tier` over the raw `tier`, surfacing the verifier's correction rather than the classifier's original (wrong) call.

**S3 + CloudFront set up manually in the console** (matching the RDS precedent — not IaC), bucket kept private with CloudFront Origin Access Control rather than public static website hosting. One real bug found only by actually loading the live URL: the root path (`/`) 403'd while `/index.html` directly returned 200 — `DefaultRootObject` had silently not been saved during the console wizard despite being set in the steps. Fixed directly via `aws cloudfront update-distribution` (faster and more reliable than sending another round of console instructions), then re-verified after waiting for the distribution to finish re-deploying (`Status: Deployed`, not just "update accepted"). `scripts/deploy_frontend.sh` wraps `aws s3 sync` + a CloudFront invalidation for future updates.

**One environment issue hit and fixed along the way, unrelated to the app itself:** the `aws` CLI (an x86_64 binary) stopped running entirely mid-Part with `bad CPU type in executable` — Rosetta 2 was missing from this Apple Silicon Mac. Fixed with `softwareupdate --install-rosetta --agree-to-license` (a standard, reversible Apple-provided compatibility layer, not a risky system change) rather than treating it as a blocker requiring your intervention.

**Real live verification, end to end, from a real browser's perspective (not just curl against the API in isolation):** fetched the live frontend URL directly, confirmed it serves `index.html` with the correct `API_BASE` baked in, then replayed the *exact* cross-origin requests the page's own JS makes (`Origin: https://d30z0su1b3sesp.cloudfront.net` against both `/api/tickers` and `/api/reports/AAPL`) and confirmed both the 200 status and the `Access-Control-Allow-Origin` header the browser actually checks.

- [x] `CORSMiddleware` added to `rest.py` (`allow_origins=["*"]`) + test
- [x] `frontend/index.html` — static page, curated-ticker dropdown, full finding rendering (tier, category, reasoning, confidence, both excerpts)
- [x] `scripts/deploy_frontend.sh` (`aws s3 sync` + CloudFront invalidation)
- [x] S3 bucket + CloudFront distribution with OAC set up (your action, console)
- [x] `DefaultRootObject` bug found and fixed via CLI after a live 403 on `/`
- [x] Rosetta 2 installed to fix a broken `aws` CLI (environment issue, not app code)
- [x] Live frontend verified at **https://d30z0su1b3sesp.cloudfront.net**, including the real cross-origin API calls it makes

**Current sub-step:** none -- Part 7 complete, merged to `main`. (README's API/MCP usage section, listed as the one remaining item above, was added in a later cleanup pass.)

**Open decisions / blockers:** none. Live URLs for this Part: API at `https://hev6qqrvhg.execute-api.us-east-2.amazonaws.com` (`/api/...` for REST, `/mcp` for the MCP server), frontend at `https://d30z0su1b3sesp.cloudfront.net`.

## Part 8 -- Pipeline Cost Reduction (branch `part8-pipeline-cost-reduction`)

**What prompted this Part:** the curated-ticker list looked like a static demo (~30 hardcoded tickers) rather than a live tool, which raised the obvious follow-up -- what would it actually cost to open this up to a couple of real users hitting it through Claude via MCP? A full pipeline-cost audit found the answer was already `$0` per query for anything already cached (the read API is pure Postgres reads, exactly as designed in Part 7) -- the only real cost lives in the classify/verify LLM calls that run once per filing pair, and specifically: both calls send a "matched" section's **entire** body text (often 60K-140K+ characters per side), and verify pays that cost a **second time** for text classify already saw, at a higher reasoning effort on top of that.

**A real scope correction, worth recording honestly.** The cost audit produced 6 candidate mitigations. Two of them -- a hard per-day budget guardrail and validating a ticker via EDGAR before spending anything -- only make sense if something lets an outside user actually trigger a *new*, billed pipeline run. Rather than flagging that dependency, the first pass at this Part silently assumed the answer was yes and drafted a full implementation plan for an entire on-demand-ingestion feature that was never actually requested: a second async Lambda, a job-status table, a spend-ledger table, a new MCP tool, and SAM/IAM/CloudWatch changes to support it. Called out directly and corrected before any of that code was written -- the plan document was deleted, and the two guardrail items were dropped entirely. The system stays exactly as Part 7 shipped it: read-only, serving only tickers already ingested via the existing manual CLI scripts. The lesson: a hypothetical framing in an analysis ("if I were to let users trigger this...") is not the same as a decision to build the thing being hypothesized about, and treating it as one wastes real implementation effort on an unconfirmed premise.

**What actually shipped -- two independent, unconditional cost cuts to the pipeline itself, regardless of how it's ever triggered:**

- **Local diff before either LLM call** (`src/agents/diffing.py`): a line-level diff (stdlib `difflib`, no new dependency) between a "matched" alignment's older and newer section text, keeping only changed lines plus 2 lines of surrounding context. Falls back to sending the full original text when there's nothing in common or the diff barely shrinks anything (e.g. genuinely unrelated sections), so it never produces a worse prompt than today's baseline. Section text is already one normalized line per original document line (`section_parser._flatten_and_normalize`), so line-level diffing lines up with real prose units for free.
- **Verify stops resending the same text.** `verifier._build_batch_user_prompt` now recomputes the identical diff (pure function, always agrees with what classify saw) instead of sending the full section body a second time -- this alone removes one entire redundant full-text payload per alignment.
- **Content-hash cache** (`src/storage/llm_cache.py`, new `llm_cache` table): `build_graph()` gained an optional `cache_conn` parameter -- when passed, classify/verify results are cached by a hash of (section text, claims, model, prompt version, reasoning effort) and replayed on an identical rerun instead of re-billing OpenAI. Defaults to `None` (no caching, byte-identical old behavior), so every existing caller was unaffected except `scripts/run_pipeline.py`, which now passes its own `conn` and gets the caching benefit for real.
- A critical invariant proven by a dedicated test, not just asserted: the verifier's Layer-1 hallucination check (`excerpts_verified`) substring-matches a cited excerpt against the **full, undiffed** `body_text` from Postgres -- never against whatever diffed text an LLM was actually shown -- so shrinking the prompt can never let a real hallucination slip past the free deterministic check.

**Reasoning-effort measurement (item 3 of the original 6), decided empirically, no source change needed to test it:** `verify_findings_for_alignment` already exposed `reasoning_effort` as a keyword argument, so comparing `"medium"` (today's default) against `"low"` needed only a `functools.partial` injected via `build_graph(verify_fn=...)` from a throwaway script -- never touching `verifier.py`. Real golden-set results:

| | precision | recall | TP/FP/FN/TN |
|---|---|---|---|
| medium (kept) | 94.4% | 94.4% | 17/1/1/5 |
| low | 94.1% | 88.9% | 16/1/2/5 |

Recall dropped a full 5.6 points at `"low"` -- one genuine finding that `"medium"` caught was missed. For a tool whose entire premise is *not missing material changes*, that's a worse trade than whatever marginal token savings `"low"` offers, especially since the diffing change above already cut verify's input size independent of the reasoning-effort setting. `DEFAULT_REASONING_EFFORT` stays `"medium"`, unchanged -- a negative result, kept for the record like every other empirical check in this project, not silently discarded. (The confidence-calibration columns from this same comparison are not a reliable signal either way -- only one false positive occurred in each run, so an "average" over a single data point is noise, not evidence.)

The `"medium"` row above also happens to be this project's first real post-diffing eval measurement, and it holds up fine against the Part 6 baseline (94.4% recall now vs. 100% then, well within the run-to-run LLM-output variance `EVAL_REPORT.md` already documents as expected) -- evidence the diffing change didn't quietly degrade classifier/verifier quality while cutting its input size.

- [x] Full pipeline cost audit (highest-cost step identified: verify's redundant full-text resend at a higher reasoning effort)
- [x] Scope correction: on-demand-ingestion plan drafted, found to rest on an unconfirmed premise, deleted before implementation
- [x] `src/agents/diffing.py` + tests
- [x] Classifier wired to diff matched sections instead of full text; regression test proving the prompt actually shrinks
- [x] Verifier wired to the same diff instead of resending full text; regression test proving the prompt actually shrinks
- [x] `llm_cache` table + `src/storage/llm_cache.py` + tests
- [x] `build_graph(cache_conn=...)` wired with cache-check/cache-write wrappers around classify/verify; `scripts/run_pipeline.py` updated to use it
- [x] Reasoning-effort `"medium"` vs `"low"` measured live against the golden set; kept `"medium"`, decision and numbers recorded here
- [x] `EVAL_REPORT.md` updated with real post-diffing numbers (aggregate only -- see the report's own note on why per-case detail wasn't regenerated)
- [x] Full test suite green throughout (119 passing, up from 105 at the start of this Part)
- [x] Bookkeeping (this update)
- [x] `src/connectors/section_parser.py` fix (see below) -- landed on this branch after the above, before merge

**A real parsing bug found while expanding the curated set past 6 companies, not from this Part's own work but fixed on this branch.** `_select_real_headings` picked the *last* heading candidate with a large gap to the next one -- correct when a filer's real heading appears exactly once, wrong when a filer prints "Item 7"/"Item 8" as a running page header on every page of a long section (confirmed live on a real MSFT filing: 16 and 40 repeats), which made it select the last repeat -- deep in trailing boilerplate -- instead of the true heading, and produced 0 findings for MSFT that read as "nothing material changed" but was actually "the classifier never saw real content." Root-caused by re-parsing real filing HTML and inspecting every candidate rather than guessing. Fixed with `_exclude_table_of_contents`, which identifies and drops the whole leading ToC block at once (a contiguous run of distinct item_keys with small gaps) instead of judging each candidate's gap in isolation -- the isolated-judgment approach also had a second live bug, a single anomalously large gap inside PG's own ToC entry for Item 8 that fooled the per-candidate check into treating the ToC line as the real 116,000-character Financial Statements section. Verified against all 6 previously-correct companies (byte-identical output) plus MSFT (33 real findings instead of 0). Two new regression tests. Two more real filer patterns found and *not* chased -- documented as known limitations alongside WFC/COST rather than patched: JPM incorporates Item 7/8 by reference to page numbers (same class as Wells Fargo), and Visa has an inline mid-sentence "see Item 7 of this report" reference that matches the heading pattern.

**Current sub-step:** none -- Part 8 complete.

**Open decisions / blockers:** none. Items 5 and 6 from the original cost-audit list (a per-day budget guardrail and EDGAR ticker validation before spend) remain deliberately unimplemented -- both only matter if a live trigger surface for new, user-initiated pipeline runs is ever actually built, which it was not.

## Part 9 — Observability & CI Hardening (branch `part9-observability-and-hardening`)

**What this Part adds:** production-maturity signals that were the actual gap after Part 8 -- the pipeline and API worked, but nothing was observable in production terms (stdout `print()` only, no metrics, no structured logs) and CI had zero security posture beyond "does it work." Two independent additions, both explicitly *not* new AI capability, per the standing scope for this Part: structured observability, and CI-level dependency/secret scanning plus a real health check.

**Structured logging, no new dependency.** `src/observability.py` is a ~60-line hand-rolled JSON log formatter over stdlib `logging` -- deliberately not `structlog`/`python-json-logger`, since both the deployed Lambda (CloudWatch captures its stdout automatically) and any local script already have a place these JSON lines land without any new AWS resource, agent, or third-party service. `get_logger()`, `log_event()`, and a `timed()` context manager (logs `duration_ms` on exit, success or exception, plus whatever fields the caller adds during the block) are the whole public surface.

**Instrumented at every layer that previously had zero visibility:**
- `src/agents/graph.py`: each of the three pipeline stages (align/classify/verify) logs its own duration plus stage-specific counts (matched/removed/new alignments; findings produced; credible vs. hard-failed verifications). The content-hash cache added in Part 8 now logs `llm_cache_hit`/`llm_cache_miss` per call -- this was previously invisible even though the mechanism already existed.
- `src/agents/classifier.py` / `verifier.py`: every real OpenAI call logs `input_tokens`/`output_tokens`/`total_tokens` from the Responses API's own `usage` field (confirmed live that `response.usage` exists on this SDK version before writing code against it -- `openai.types.responses.response_usage.ResponseUsage` has `input_tokens`, `output_tokens`, `total_tokens`), via a shared `log_usage()` helper in `_llm_utils.py` so classify and verify don't duplicate the extraction logic. Usage is `None`-tolerant by construction, since test doubles don't set it.
- `src/api/rest.py`: a `log_requests` middleware logs method/path/status/duration for every HTTP request -- this is the part of the system that's actually deployed and running 24/7, and it had no logging at all before this.
- `src/api/mcp_server.py`: all three tools wrapped in the same `timed()` helper, logging tool name, relevant argument (ticker/finding_id), and a `found` flag alongside duration.

**A real `/health` endpoint, deliberately not built on the existing `_get_conn` dependency.** The existing pattern assumes a successful connection and lets a failure surface as an unhandled 500 -- exactly wrong for a health check, whose entire job is to report that failure cleanly. `GET /health` catches the connection attempt explicitly and returns a generic `{"status": "degraded", "database": "unreachable"}` at 503 -- the real exception (which can contain hostnames/driver internals) is logged server-side only via `logger.exception()`, never put in the public response body. Covered by a test that plants a real secret-looking string in the simulated exception and asserts it never reaches `response.text`.

**CI hardening: a new `security` job, independent of `test` and `eval`.** Runs on every push and PR (unlike `eval`, these are free -- no reason to restrict them): `uv export` the lockfile to a plain requirements file, then `uvx pip-audit -r` it for known CVEs (verified live against this project's real 85 resolved dependencies before writing it into CI -- zero known vulnerabilities at time of writing, and `uvx` means pip-audit itself is never added as a project dependency). Secret scanning via `gitleaks/gitleaks-action@v3` -- deliberately not `@v2`, confirmed via the action's own current docs that v2 stops working once GitHub finishes removing the Node 20 runtime it depends on (rolling out through September 2026), and v3 needs no license for a personal public repo.

- [x] `src/observability.py` (JSON formatter, `get_logger`, `log_event`, `timed`) + 6 unit tests
- [x] Pipeline stage timing + cache hit/miss logging in `graph.py`
- [x] Per-call OpenAI token usage logging in `classifier.py`/`verifier.py` via a shared `_llm_utils.log_usage` helper
- [x] REST request-logging middleware + `GET /health` (generic-on-failure, no detail leakage) + 3 new tests
- [x] MCP tool-call logging (all 3 tools) + 1 new test
- [x] CI `security` job: `pip-audit` (dependency CVEs) + `gitleaks-action@v3` (committed secrets)
- [x] Full test suite green throughout (132 passing, up from 120 at the start of this Part)
- [x] Bookkeeping (this update)

**Current sub-step:** none -- Part 9 complete.

**Open decisions / blockers:** none. Not done, and deliberately out of scope for this Part per the original 5-idea list this was picked from: confidence-calibration-at-threshold analysis (idea #1) and Alembic migrations (idea #4) remain candidates for a future Part.

## Part 10 — Simplify Infra: Supabase + Render + Vercel (branch `simplify-infra-supabase`)

**Why:** by this point the AWS footprint (Lambda + API Gateway via SAM, a Makefile fetching manylinux wheels, a Mangum lifespan workaround, S3 + CloudFront, and an `export_to_s3.py` step syncing SQLite results into per-ticker JSON) was far more infrastructure than a read-only API over a few hundred rows needs. It replaces all of that with one Postgres database (Supabase), one long-running uvicorn process (Render) and one static site (Vercel), all free tier.

**What changed:**
- **Storage:** SQLite to Postgres (`psycopg` 3, `dict_row`). One schema is used by both the pipeline and the API, so the export step is gone. Proper types (`DATE`, `TIMESTAMPTZ`, `BOOLEAN`). Ids are `GENERATED BY DEFAULT AS IDENTITY` so existing ids could be imported.
- **RLS on every table with no policies.** Supabase serves the `public` schema over PostgREST to anyone holding the anon key. Our code connects as the table owner, which bypasses RLS, so nothing else changes. Pinned by a test that reads `pg_class.relrowsecurity`.
- **Serving:** `src/api/app.py` is a plain ASGI app (REST at `/api`, MCP at `/`) behind a lazy psycopg pool (`src/api/db_pool.py`, max 5 connections). `lambda_handler.py` and its Mangum once-per-container session-manager workaround are deleted: uvicorn runs the lifespan exactly once, which is all `StreamableHTTPSessionManager.run()` ever needed. `/api/health` runs `SELECT 1` and degrades to a generic 503.
- **Tests:** the storage and API tests now run against a real Postgres (the `pg_conn` fixture on `TEST_DATABASE_URL`). That closes the trade-off recorded in Part 2, where Postgres could only be stub-tested. CI runs a `postgres:17` service container with `REQUIRE_PG=1`, so a misconfigured database fails the build instead of skipping silently.
- **Removed:** `infra/`, `Makefile`, `scripts/deploy*.sh`, `scripts/export_to_s3.py`, `src/storage/s3_store.py`, `boto3`, `mangum`. Added: `render.yaml`, `.github/workflows/keepalive.yml` (a daily health ping, since Supabase's free tier pauses after 7 idle days), and one `API_ORIGIN` constant in the frontend.

**Data migration, with a real catch.** The local SQLite file only held AAPL (1 finding). The 12 tickers' 236 findings existed only in the S3-published reports. So `scripts/import_published_reports.py` imports from the old public API, or from the JSONL backup at `data/published_reports_backup.jsonl`, rather than from SQLite. It keeps every filing and finding id so citations stay stable, advances the identity sequences past them, is idempotent, and reads every report back through `get_report()` to check it matches the source. Sections and the LLM cache were never published. Sections can be re-fetched free via `ingest_ticker` (upsert by accession keeps the ids). The script and its tests were deleted once the import into Supabase was done and verified. They're in git history (PR #13) if they're ever needed again.

**Parity verified byte-for-byte, not assumed.** The first comparison exposed a format difference: the old API emitted timestamps as `…889724Z`, while Python's `isoformat()` gives `+00:00` (and the session time zone leaks in). Fixed in `queries._jsonable`: UTC, `Z` suffix, independent of session time zone, with a test. After that, `/tickers`, all 12 `/reports/{t}` and sampled `/findings/{id}` responses from the new app (on a local Postgres loaded by the import script) were `cmp`-identical to the live AWS API. The Render build and start commands were run against a clean `git archive` of the branch: health ok, and openai/scipy absent from the build. The frontend was checked in Chrome against the new backend.

- [x] Postgres storage layer + RLS + real-Postgres integration tests + CI service container
- [x] API reads Postgres; Lambda, Mangum, S3 and the export step removed
- [x] One-time import of the published reports, with built-in read-back verification
- [x] `render.yaml` + keepalive workflow
- [x] Frontend points at Render; free-tier cold-start message
- [x] AWS infra files removed; README rewritten (architecture, why this stack, local setup, deploying)
- [x] Manual: create the Supabase project, run the import, create the Render and Vercel services (your action)
- [x] Cleanup: one-time import script and the obsolete local SQLite file removed
- [x] Manual: tear down the AWS resources (your action)

**Current sub-step:** none. Part 10 is complete and live on Supabase + Render + Vercel.

**Open decisions / blockers:** RAG (chunking, pgvector, hybrid search, cited Q&A, retrieval eval) is deliberately not part of this Part. It will be designed separately on its own branch.


## Part 11 — OpenRouter Provider Layer + LLM Cost Ledger (branch `openrouter-cost-ledger`)

**Why:** analyzing 12 companies had cost more than $10, with no record of where it went: token counts were logged to stdout and never kept. Before making anything cheaper (filtering out trivial diffs, trying cheaper models, a cascade), the cost has to be measurable per stage and per section. OpenRouter also opens up other vendors' models behind one OpenAI-compatible API, which the model comparison in a later Part needs.

**What changed:**
- **`src/llm/client.py`, one provider layer.** It is the only place a chat model is called. It uses `chat.completions.parse` with the existing Pydantic schemas as `response_format`, which replaces OpenAI's Responses API (`src/agents/_llm_utils.py` is deleted). Default model: `openai/gpt-5.4-mini`, the same model as before, so this Part changes cost visibility, not answer quality.
  - **`max_tokens` is always set** (16k, reasoning included). Found empirically: without it, OpenRouter reserves credit for the model's whole 65k output window and returns 402 on a low balance, even for a 50-token answer.
  - **`provider.require_parameters: true`**, so a request is never routed to a provider that would silently ignore the JSON schema.
  - **Smarter retries.** It retries 429, 5xx and malformed or truncated output, and fails fast on other 4xx (bad request, bad key, out of credits, unknown model). Retrying those can only fail again. A 429 waits for the rate-limit window (`Retry-After`, otherwise 5/10/20/40/60s plus jitter, up to 6 attempts), and the SDK's own retries are off so only one policy applies. See the eval run below for why.
  - **It never raises.** A failure degrades to "no findings / no verification" as before, but now it always produces a usage record, so failures show up in the ledger instead of disappearing.
- **One key.** Embeddings (`src/embeddings/client.py`, the same `text-embedding-3-small` model and 1536-dim vectors) and the eval's Ragas judge also go through OpenRouter, so `OPENROUTER_API_KEY` is the only model key.
- **`llm_calls` table, the cost ledger** (RLS enabled). One row per embed, classify or verify call: run id and label, stage, section, model (`openai/gpt-5.4-mini`, `text-embedding-3-small`), the provider that actually served it, input/output/reasoning/cached tokens, `cost_usd` as `NUMERIC` (exact, as reported by OpenRouter, not computed from a price table), latency, success/error and generation id. `CostLedger` collects a run's records thread-safely, since the graph fans calls out over a thread pool. `build_graph(on_usage=...)` threads it into all three stages.
- **Visible everywhere.** `run_pipeline` records each run and prints its cost. `scripts/cost_report.py` lists runs, or breaks one run down by stage and section. `EVAL_REPORT.md` gains a Cost section (per case, total, average per filing pair). That column will be compared across models later. With `DATABASE_URL` set, the eval also writes its calls to `llm_calls` as `eval:<TICKER>`.

**Verified against the real API, not just mocks:**
- A real OpenRouter call through the new layer: NKE Item 3 (golden set: unchanged boilerplate) was classified correctly as no finding, for $0.000591 (650 input / 23 output tokens, served by OpenAI). It was recorded in Postgres and rendered by `cost_report`.
- The same call with a 16k cap on a near-empty balance returned 402, was attempted exactly once, and was recorded as a failed, unpriced call.

**First real eval run on OpenRouter: two bugs, and a result that must not be trusted.**
- It deadlocked: three cases ran `init_db` concurrently, and concurrent `CREATE TABLE IF NOT EXISTS` deadlocks in Postgres. Fixed by creating the schema once before the cases fan out.
- The second run completed (pipeline calls $0.40), but recall read 50% against 94% before. The log showed why: 12 of 24 classify calls got 429 from OpenRouter's new-account limit (20 requests/minute per model), and the old 0.5-4s backoff retried inside the same minute, so those calls degraded to "no findings". That report was discarded, not committed. The rate-limit-aware retry above is the fix. The general lesson: a call that fails quietly reads as "nothing material", so failed calls must stay visible in the ledger.

**A correction to an earlier guess.** The verifier was suspected of resending whole sections. For matched sections it doesn't: it already sends only the changed regions. Whole sections are sent only for sections that are new or removed in the newer filing. The ledger is now the way to find the real cost drivers.

- [x] Provider layer on OpenRouter (structured output, token cap, routing, retry policy)
- [x] `llm_calls` ledger + `CostLedger` + `build_graph(on_usage=...)`
- [x] `run_pipeline` cost summary, `scripts/cost_report.py`, eval report Cost section
- [x] Embeddings and the Ragas judge on OpenRouter; embedding calls in the ledger
- [x] Eval writes to `llm_calls`; schema created once (deadlock fix); rate-limit-aware retries
- [ ] Manual: re-run the eval with the retry fix, commit the new `EVAL_REPORT.md` (your action)

**Next:** use the ledger's numbers to drive the cost cuts (a code-only filter for date/number-only diffs; trimming what the verifier sees), then compare models on the golden set: precision, recall and $ per filing pair.

## Part 12 — Cited Filing Search: RAG with Provable Quotes (branch `rag-cited-search`)

**Why:** the project could answer only "what changed between two 10-Ks?". This Part lets anyone ask any question about the filings and get passages back, where every quote can be proven word-for-word. The design keeps the owner's bill near zero: the server never writes answers.

**What changed:**
- **`chunks` table + pgvector.** Each section is cut into 2400-character, whitespace-normalized chunks overlapping by exactly 500. A generated `tsvector` handles keyword search and `vector(1536)` holds the embedding. There's no ANN index on purpose: at a few thousand rows an exact scan is fast and stays exact under filters. CI now runs `pgvector/pgvector:pg17`.
- **One rule for "same text"** (`src/quotes.py`): whitespace (including NBSP) collapsed, curly quotes and en/em dashes folded. The verifier, the chunker and `verify_quote` all use it.
- **The 500 overlap is a proof, not a guess.** Any passage of at most 500 characters lies whole inside one chunk. A property test checks 300 random substrings. That's why `verify_quote` caps quotes at 500 and can be a single `strpos` in SQL.
- **Hybrid search, one SQL statement** (`src/rag/search.py`): cosine-distance rank and full-text rank, top 40 each, fused with 1/(60 + rank). Without a query embedding it runs keyword-only.
- **MCP `search_filings` + `verify_quote`, REST `/api/verify`.** Search returns passages, not answers; the caller's model writes the answer. The one server-side model call, a query embedding, has a budget of 2,000 a day counted from the `llm_calls` ledger. It falls back to keyword search when there's no key, no budget left, or OpenRouter fails. `openai` and `tenacity` moved into the API's dependencies; `tiktoken` is only imported for long inputs, so the API still doesn't need it.
- **Sample answers, offline** (`src/rag/answer.py`, `scripts/build_sample_answers.py`): 8 questions across 8 companies, each topic checked to exist in the stored filings first. A citation survives only if its quote is verbatim in a retrieved chunk, and a sentence survives only if it carries a surviving citation. Otherwise the answer is "The filings don't clearly answer this."
- **Website:** "Ask the filings" (static JSON, so a click costs $0) and "Check a quote" (free SQL). Both were checked in Chrome against a local API.
- **Retrieval eval** (`src/eval/retrieval_eval.py`): 24 questions. 12 use the filing's words; 12 paraphrase with no shared content word, which a test enforces. All 24 gold quotes were confirmed present in the stored section text before the fixture was committed.
- **`scripts/backfill_sections.py`:** a free fill-in of section text for AAPL, SBUX and V without pulling their newer 10-Ks. `ingest_ticker` would have switched their live reports to a pair with no findings.

**Not run here (paid; the owner runs them):** `build_chunks`, `build_sample_answers`, `retrieval_eval`. Their results (eval numbers, sample answers) land in `RETRIEVAL_EVAL.md` and `frontend/sample_answers.json`.

- [x] pgvector + chunks schema, chunker, quote normalization
- [x] Backfill, chunk store, hybrid search, verify_quote
- [x] MCP tools, `/api/verify`, embedding budget, Render dependencies
- [x] Offline sample answers, website sections, retrieval eval
**Fixes after the first real runs:**
- **Keyword search required every word of the question** (`websearch_to_tsquery` ANDs terms). Filings say "we", not the company's name, so plain-language questions matched almost nothing. Now any word may match, minus words found in more than 10% of the searched chunks (a company's own name, "fiscal"). Keyword-only hit@5 on the 24-question eval, measured on Supabase with no model calls: 21% → 46% (keyword questions 42% → 67%, paraphrases 0% → 25%). 10% sits mid-plateau: 8–15% scored the same.
- **Sample answers lost sentences.** The model wrote markers after the period ("claim. [1][2] Next..."), so splitting moved them onto the next sentence, dropping the first and misattributing citations. Markers are now moved before the period first. The test is built from the real failure.
- Three sample questions that came back unanswered (MSFT, KO, PG) were replaced with ones keyword search alone already answers at rank 1.

- [x] Enable `vector`, backfill, build_chunks, first build_sample_answers and retrieval_eval (your action)
- [ ] Manual: re-run build_sample_answers and retrieval_eval with the fixes; set `OPENROUTER_API_KEY` on Render (your action)
