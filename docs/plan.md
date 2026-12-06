# Build plan

One milestone at a time. Each ends with tests passing, `docs/explain/<M>.md` written, boxes ticked and a commit.
**OWNER WRITES** = Claude Code creates the file with TODOs and failing tests only; the owner implements it.

## M0 — Skeleton
- [x] Folder layout: `src/org_intel/{config,ingestion,query,clients,stores,api}`, `tests/`, `data/` (gitignored)
- [x] `docker-compose.yml`: Milvus standalone (2.5+, for built-in BM25), Postgres, Neo4j Community, with health checks
- [x] Settings class (pydantic-settings) reading `.env`; config loader for `config/client.yaml`
- [x] FastAPI app with `/health` that checks all three databases
- [x] `Makefile` or scripts: `up`, `down`, `run`, `test`; fill in the Commands section of `CLAUDE.md`
- Owner: install Docker Desktop + Python 3.12; copy `.env.example` → `.env`
- Done when: `/health` reports all three databases OK and `pytest` passes

## M1 — NVIDIA clients
- [x] Clients for LLM (chat), embedding (query vs document mode), reranker. Model names and URLs from settings
- [x] Disk cache for every response + retry with backoff on 429
- [x] Script `scripts/smoke_nvidia.py`: one call to each model, prints timing
- [x] Verify the exact model IDs and endpoints on each model's build.nvidia.com page
- Owner: create the build.nvidia.com API key and paste it into `.env`
- Done when: smoke script succeeds; second run is served from cache

## M2 — Synthetic dataset + golden set
- [x] ~20 documents for one department (Quality): SOPs, QC reports with tables, supplier specs, contracts, as PDFs in `data/samples/`
- [x] Plant facts for every failure type: part codes (e.g. HX-4421), near-duplicate SOPs, 2 versions of some docs, contracts with/without clauses, facts spread across docs, a few multi-column PDFs
- [x] `eval/golden.yaml`: ~40 questions with answer, source docs, failure_type, answerable (10–15% unanswerable)
- Owner: read 5 documents and 10 questions; check they look realistic
- Done when: generator is re-runnable and the golden set references real files

## M3 — Ingestion v1
- [x] **OWNER WRITES:** `Document`/`Chunk` dataclasses with full metadata; `Extractor` ABC + factory; `PdfExtractor` (pypdf). *Written by Claude at the owner's request*
- [x] Classifier (rules from `config/client.yaml`), chunkers (by heading, key-value, default)
- [x] Embed chunks → Milvus collection with dense + BM25 fields and metadata
- [x] `scripts/ingest.py data/samples/`; skips unchanged files (hash)
- Done 2026-12-06: 22 samples → 92 chunks (NVIDIA embeddings); 2nd run skipped all 22
- Done when: all samples ingested; re-running skips them; chunk counts printed per doc type

## M4 — Query v1
- [x] `/ask` endpoint: exact-ID lookup → embed query → hybrid search (latest-only + access filters) → rerank → decline check → answer with citations
- [x] Threshold and top-N in config (threshold calibrated on the golden set: -2.9; see `docs/explain/M4.md`)
- Owner: ask 10 questions by hand, note what fails
- Done when: answers cite sources; an unanswerable question gets "not found"

## M5 — Evaluation
- [x] `scripts/evaluate.py`: Recall@5, MRR (with vs without reranker), answer correctness via LLM judge, scorecard per failure type, decline rates
- [x] Results saved to `eval/results/<date>.json` + a short markdown summary
- First run 2026-12-06: 25/35 correct, 6 partial, 0 wrong, 4 false declines, 5/5 correct declines, Recall@5 0.97
- Done when: one full run completes; owner can read the scorecard

## M6 — Structured extraction + summaries
- [x] At ingestion: extracted fields + yes/no attributes → Postgres; one summary per document → Milvus
- [x] Route: numbers / negation / trend questions → text-to-SQL; theme questions → summaries
- Done when: scorecard improves on `numbers`, `negation`, `global_summary`
  - Round 1 (2026-12-06, router off → on): numbers 5/8 → 7/8, negation 2/6 → 6/6, global_summary 4/5 → 3/5 ✗
  - Round 2 (after the 4 next steps): numbers 5/8 → **8/8**, negation 2/6 → **5/6**, global_summary 4/5 → **5/5**: met.
    One regression on Q01–Q40 (Q27 correct → partial). See `docs/explain/M6.md`, "Round 2"

## M7 — Simple UI
- [x] Streamlit page: ask a question, see answer, citations and which route was used
- Owner: record the first demo video
- Done when: the full flow works end to end from the UI
  - Done 2026-12-06: checked in Chrome against the live API (search, SQL, access-level decline, unknown code). See `docs/explain/M7.md`

## Later (follows the learning weeks)
Graph + entity resolution (Neo4j) · agent router + decomposition · NeMo Retriever extractor swap · Guardrails · scale ladder · Docker deploy to Oracle Cloud free VM · monitoring
