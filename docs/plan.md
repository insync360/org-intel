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

## M8 — Backend for the showcase: memory, live trace, documents, graph, better eval
- [x] **Conversation memory:** `/ask` accepts `history` (last N turns, N in config). A light Nemotron call rewrites a follow-up into a standalone question before routing; the response includes `rewritten_question`. Empty history = new chat
- [x] **Follow-up tests:** add 6+ follow-up questions to the golden set (Q48+, each with its earlier turn) and score them
- [x] **Live trace:** `POST /ask/stream` (server-sent events) emitting one event per step: understood, rewritten, routed, sql_written, guarded, rows/passages found, reranked, declined or answered, each with its detail (SQL text, row count, scores)
- [x] **Documents:** `GET /documents` (register: doc no, title, type, rev, effective date, is_latest, access); `POST /documents` (upload) starts a background ingest job; `GET /jobs/{id}` reports the 7 stages (extract, classify, chunk, facts, summary, embed, store)
- [x] **Citations:** `GET /documents/{doc}/file` serves the PDF so a citation can open at its page
- [x] **Scorecard:** `GET /eval/latest` and `GET /eval/compare` return the numbers the Proof screen shows
- [x] **Graph (read-only):** `GET /graph` returns entities and links (machine → part from defects; part → component → supplier → contract from facts and specs). Built from Postgres facts for now; the Neo4j milestone keeps the same JSON shape
- [x] **Eval additions:** retrieval precision@5, faithfulness (LLM judge: every claim supported by a cited source), latency p50/p95 measured with the cache off
- [x] **Security before any shared link:** the app connects to Postgres as a non-superuser login role (new secret in `.env.example`); every endpoint needs the API key
- Done when: a follow-up like "When does the Lakeside one end?" is answered correctly; the stream shows every step; all new endpoints have tests
  - Part A done 2026-12-07: app logs in as `kb_app` (not a superuser), key on every endpoint, memory via a rewrite step. Follow-ups read correctly 7/7 with memory vs 2/7 without; Lakeside answered 2027-01-31. See `docs/explain/M8.md`
  - Part B done 2026-12-07: `/ask/stream` (one pipeline, a trace listener on the side), document register, upload + background job with 7 live stages, PDF file route; all read as `kb_reader` (404 for files above your level). 334 tests pass
  - Part C done 2026-12-07: `/graph` (21 entities, 18 links as confidential; no contracts as internal), `/eval/runs`, `/eval/latest`, `/eval/compare`; precision@5 0.67, faithful 45/46, latency p50/p95 with the cache off. **M8 done.**

## M9 — Showcase web app (`web/`), built to `docs/design/`
- [x] React + Vite + TypeScript; styles from the tokens in `docs/design/README.md`; four routes: Ask, Knowledge, Proof, How it works
- [x] **Ask:** chat with memory and New chat; role switch; answer cards with numbered citations and the record table; route panel drawn from the live trace (SVG, smooth curves per design); Show the query
- [x] **Knowledge:** register with filters; upload with the live intake line; graph with Network view (force layout: react-force-graph or Cytoscape.js) and Path view (custom SVG), styled per design
- [x] **Proof:** tables and bars from `/eval/latest` and `/eval/compare`
- [x] **How it works:** static, per design
- [x] Streamlit page stays as a fallback
- Owner: compare each screen with `docs/design/screens/*.png` and list differences
- Done when: the full demo flow works in the browser and matches the design

## M10 — Deploy to AWS: a test link others can use
Target: one EC2 instance running the same docker-compose stack (API + web app + Milvus + Postgres + Neo4j), HTTPS, login required. Models stay on build.nvidia.com.
- [x] `docker-compose.prod.yml`: API, built web app served by Caddy (automatic HTTPS), databases with persistent volumes, restart policies, no database ports exposed to the internet
- [x] Images must run on ARM (Graviton). If one doesn't, say so and fall back to an x86 instance type
- [x] Login in front of everything (app login with users from `.env`, or Caddy basic auth as a first step); every API call needs it
- [x] `deploy/README.md`: step-by-step owner guide (launch instance, security group, Elastic IP, DNS, first deploy, update, stop/start to save money, backups)
- [x] `./dev.ps1 deploy` (was `scripts/deploy.sh`; PowerShell + `deploy/server.sh`): from the laptop, over SSH: pull the latest `main` on the server, build, `docker compose up -d`, run the health check, print the URL
- [x] On first deploy: load the sample documents ~~and run `./dev.ps1 eval` on the server~~ (not needed: scorecards are in git, so Proof has data)
- [ ] Optional later: GitHub Actions deploys on every push to `main`
- Owner: AWS console steps from `deploy/README.md` (instance, Elastic IP, security group 22 from your IP only, 80/443 open; a domain or subdomain pointing at the Elastic IP); put the production `.env` on the server, never in git; set an AWS budget alert
- Done when: someone on another network opens the HTTPS link, logs in, asks a question, sees the route, uploads a PDF and finds it in the register
- Fallback for a quick look from the laptop: Cloudflare Quick Tunnel with `--allowed-mail`

## M11 — Answer completeness (judged on fresh questions)
- [ ] Answers include the conditions, limits, dates and revision the question implies (Q01, Q03, Q28, Q31, Q35), and SQL answers name the contrasting rows (Q18, Q27)
- [ ] Judge the change on new questions, not the ones used to tune it

## M12 — A proper application: accounts, saved chats, smarter replies, knowledge management
User stories: `docs/user-stories.md`. Approved plan: `docs/M12-plan.md`. Explained in `docs/explain/M12.md`.
- [x] In-app sign-in (users + sessions in Postgres schema `app`, bcrypt, lockout); the role decides what each person sees, on the server; admins "view as" a lower level; Admin page for people
- [x] Saved chats: sidebar (new, switch, rename, delete), `/c/<id>` URLs, history from the database, Stop, Copy, 👍/👎
- [x] General replies ("hi", "what can you do") without a search; closest passages on a decline; suggested follow-ups; admin lists of 👎 and unanswered questions
- [x] Eval before and after: no regression (`docs/explain/M12.md`)
- [x] Admin: empty the knowledge base or restore the samples (a staged job, uploads moved to `data/removed`), delete one document
- [x] Route panel without overlaps (test), Retry, loading skeleton, scroll to the newest answer
- [x] Security review; `/classic` limited to administrators
- [ ] Deploy (`./dev.ps1 deploy`) and check on the server in Chrome

**M12.1 fixes after first use** (`docs/explain/M12.md`, last section)
- [x] Uploads of any size (streamed to disk; a free-disk reserve instead of a 20 MB cap)
- [x] The upload queue lives on the server (`GET /jobs`): switching tabs or reloading no longer loses it
- [x] Every tab stays alive and remembers where you were
- [x] A time estimate per document and for the whole queue, learned from real uploads
- [x] Documents without a classification line get a default access level (before: invisible); repaired at startup

## M12.2 — Manuals: tables kept whole, passages cut at sections (the weakness report, steps 4–5)
An outside report scored the Haas manuals at 3.76/5. M12.1 fixed most of it (the answer step saw half of each passage).
This one fixes how the manuals are read and cut. Measured on `eval/golden-manuals.yaml`.
- [x] Tables read with their layout: pypdf's layout mode, each row on one line with its cells marked " | " (`ingestion.pdf_text`)
- [x] Manuals cut at their section headings ("4.13.1 …", "G105 …", "WIPS ALARM REFERENCE"); a passage cut mid-section names its section (`chunker: sections`, `ingestion.section_patterns`)
- [x] A reading version (`ingestion.reading_version`): when reading or cutting changes, every document is read again, on the laptop by `./dev.ps1 ingest` and on the server at API start
- [x] Eval before/after on both sets, no regressions
- [x] Deploy (the server re-reads its uploads by itself after the restart)
- Done when: the "Indr dn" table question (M11) is answered and no question of either set gets worse

## M13 — NeMo Retriever extraction (charts, tables, layout, scans)
A new extractor class next to `PdfExtractor`, picked in config. No other layer changes.
- [ ] `NemoRetrieverExtractor` using NeMo Retriever in remote mode (hosted NVIDIA endpoints, no local GPU); endpoints and options in config, key from `.env`
- [ ] Keeps the same `Document`/chunk metadata (department, doc_type, date, version, is_latest, access_level, source, page); tables and chart values become text chunks with their page
- [ ] Per doc type choice in `config/client.yaml` (e.g. scanned and chart-heavy types use NeMo Retriever, plain text keeps pypdf) so cost and speed stay in check
- [ ] Cache every response like the other NVIDIA calls; 429 retry
- [ ] Eval A/B on the same data (pypdf vs NeMo Retriever): predictions first; target `visual` 0/2 → 2/2 and `layout` 1/2 → 2/2 with no regressions; also on the public manufacturing test set (scans, tables)
- Done when: the chart and two-column questions are answered from the extracted values, and the scorecard shows no regression

## M14 — NeMo Guardrails (safety in and out)
A guard step before and after the existing pipeline, switched on in config.
- [ ] Input rails: off-topic, unsafe content, prompt injection ("ignore your instructions…"), attempts to ask for data above the user's access level
- [ ] Output rails: answer stays grounded in the cited sources; no leaking of SQL internals, keys or other users' data
- [ ] Rails defined in config files (Colang/YAML), not code; NVIDIA hosted safety models via the same API key
- [ ] Each blocked question shows as a `guarded_in` / `guarded_out` step in the live trace and on the route panel
- [ ] Red-team set: 20+ hostile questions added to the golden set (new failure type `unsafe`); eval measures blocked-correctly and wrongly-blocked rates; normal questions must not regress
- [ ] Latency cost of the rails measured (p50/p95 with the cache off)
- Done when: the red-team set is blocked, normal questions score the same, and the added latency is reported

## M15 — NeMo Evaluator / Agent Toolkit (optional, only if it beats what we have)
- [ ] Try NeMo Evaluator on our golden set and compare with our own scorecard (same questions, same answers); keep it only if it adds measures or reproducibility we don't have
- [ ] Try NeMo Agent Toolkit's profiler/optimizer on the latency problem (router and SQL steps): model choice, reasoning on/off, max tokens; keep settings only if accuracy holds
- Done when: a short write-up says what each tool added, with numbers, and what we kept

## Later (follows the learning weeks)
Graph + entity resolution (Neo4j) · agent router + decomposition · scale ladder · Docker deploy to Oracle Cloud free VM · monitoring
