# Handoff: where the build stands

Read this first when continuing on a new machine or in a new Claude Code session.
Then read `CLAUDE.md`, `docs/plan.md` and the latest `docs/explain/M*.md`.

## Status (2026-12-08)
| Milestone | State |
|---|---|
| M0 Skeleton | Done. Verified on Docker Desktop: all three databases healthy, integration tests pass. MinIO removed (see below) |
| M1 NVIDIA clients | Done. Verified 5/5 models working + second run served from cache |
| M2 Synthetic dataset | Done. 22 PDFs + `eval/golden.yaml` (40 questions). Owner review of 5 docs / 10 questions pending. M6 grew it to 32 PDFs / 47 questions (Q01–Q40 frozen) |
| M3 Ingestion v1 | Done. 22 samples → 92 chunks with NVIDIA embeddings (2048 dims) in 56 s; re-run skips all 22 with 0 API calls; only SOP-QA-001 Rev 1 and SPEC-HX-4421 Rev A are not latest |
| M4 Query v1 | Done. `/ask` + `./dev.ps1 ask`: answers cite doc/revision/page; all 5 unanswerable golden questions declined; right source in top 5 for 35/35 answerable. Owner: ask 10 questions by hand |
| M5 Evaluation | Done. `./dev.ps1 eval` → `eval/results/<date>.md`. Baseline 2026-12-06: 25/35 correct, 0 wrong, 4 false declines (visual ×2, negation, multi-hop), 5/5 correct declines |
| M6 Structured extraction + summaries | Done. Facts → Postgres (55/55 defect rows, 8/8 contracts exact), summaries, router sql/summary/search with fallback. Router off → on (round 2): 25/42 → 32/42; numbers 5/8 → 8/8, negation 2/6 → 5/6, global_summary 4/5 → 5/5. Open: Q27 regression (partial), Q18 partial |
| M7 Simple UI | Done. Streamlit page (`./dev.ps1 ui`, http://localhost:8501) talks to `POST /ask`: answer, sources, route, SQL + rows, access-level switch. Checked in Chrome. Owner: record demo video |
| M8 Backend for the showcase | **Done**: security + conversation memory (follow-ups 7/7); live trace `/ask/stream`, document register, upload jobs, PDF file route; graph from the fact tables, Proof endpoints, precision@5 / faithfulness / latency |
| M9 Showcase web app | Done: Ask (memory, role switch, citations, live route panel), Knowledge (register, upload with live stages, graph Network + Path), Proof, How it works. Live on the server |
| M10 Deploy to AWS | **Live** at https://15-252-230-2.sslip.io (login required; logins in the owner's `.env.logins`). EC2 `i-07c2fc0f9d4b40ab5`, t4g.xlarge, ap-south-1, Elastic IP 15.252.230.2. Ship changes with `git push` + `./dev.ps1 deploy` |
| M12 A proper application | Done locally: in-app sign-in with roles, saved chats with a sidebar, general replies, closest passages on a decline, suggested follow-ups, admin reset/delete, route panel without overlaps. See `docs/explain/M12.md` |

## Decisions made so far (and why)
- **Shortcuts:** `dev.ps1` (PowerShell), not a Makefile: the owner is on Windows.
- **Python:** the machine has 3.14; the project accepts >=3.12 and all tests pass on 3.14.
- **Models:** all original IDs (nemotron-3 super/nano, llama-nemotron embed/rerank v2) were retired by NVIDIA in Aug-Oct 2026 (HTTP 410).
  We now use `nemotron-3.5-super-vl-120b-a12b`, `nemotron-3.5-lightning-30b-a3b`, `nemotron-3.5-embed-1b` (2048 dims) and `nemotron-3.5-rerank-8b`.
  `./dev.ps1 smoke --models` lists what the catalog currently offers.
- **Settings:** `Settings` (databases) and `NvidiaSettings` (models) are separate, so model scripts run without DB passwords.
- **Postgres config:** separate `POSTGRES_HOST/PORT/DB/USER/PASSWORD` (not one URL), shared by the app and docker-compose.
- **Synthetic data:** generated from one fact sheet (`src/org_intel/synthetic/facts.py`); PDFs are byte-identical across runs.
  `eval/golden.yaml` is generated: never hand-edit it.
- **No MinIO:** MinIO stopped publishing free Docker images; Milvus standalone runs with `COMMON_STORAGETYPE=local`.
- **Line endings:** `.gitattributes` keeps text files LF; the generator writes LF, so regenerating on Windows changes nothing.
- **M3 Round 1** (OWNER WRITES) was written by Claude at the owner's request.
- **Latest revision** = newest effective date per doc_no (not the revision label), stored as `is_latest` on every chunk.
- **Decline:** three layers: unknown code (no calls), rerank score < `decline_threshold` (-2.9, reranker logits), LLM says NOT_FOUND. Answers without a valid citation are declined.
- **Nemotron 3.5 reasoning:** hidden reasoning comes back in `reasoning_content` and counts toward `max_tokens`, so `answer.max_tokens` is 2048.
- **Access level** is a request field in the demo; production must take it from SSO.
- **Evaluation:** judged by the same LLM (`evaluation.judge_model`); answers + judge at temperature 0 and cached, so re-runs are identical. Commit each new scorecard with the change it measures.
- **M6 data:** Jan–Jun 2026 QC reports + 4 contracts added; Q01–Q40 are frozen (fingerprint test), new questions start at Q41
  and must need more documents than `top_n`.
- **M6 SQL safety:** guard (one SELECT) + read-only transaction + timeout + row-level security as role `kb_reader`
  (no-login role, no new secret). Production: connect with a non-superuser login role.
- **M6 evaluation:** compare router off vs on on the same data (`--router`, `eval-compare`). Judge budget raised to 4096
  tokens because 2048 ran out on long answers; one judge failure remains (Q22).
- **M7 UI:** thin Streamlit client of `/ask` (no engine access, no DB passwords); `API_URL` + `API_KEY` via `UiSettings`.
  Display logic in `ui/view.py` (no Streamlit) so it is unit-tested; the page itself is tested headless with `AppTest`.
- **M8 Postgres roles:** the app logs in as `kb_app` (NOSUPERUSER, NOBYPASSRLS; owns schema `kb`); the admin account is
  only for Docker and `./dev.ps1 db-setup`. `Settings` doesn't load the admin password (`PostgresAdminSettings` does).
- **M8 memory:** the API is stateless; callers send `history`. A light-model rewrite runs first, with reasoning off
  (`memory.request_options`): with it on, Nemotron 3.5 used the whole token budget and returned nothing.
- **M8 API:** every route except `/health` is on the `protected` router (key checked); `/docs` only with `API_DOCS=true`.
- **M8 live trace:** the pipeline takes an optional trace listener per call (never stored on the shared pipeline);
  `/ask` passes none, `/ask/stream` forwards each event as SSE. The final event carries the exact `/ask` answer.
- **M8 documents:** register, totals and files are read as `kb_reader` (RLS); a file above your level is 404. Files are
  found by exact name in `UPLOAD_DIR` then `DOCUMENTS_DIR`. Uploads: one worker thread, jobs in memory (`JobStore`).
- **M8 graph:** built per request from `defects`, `components` (from specs, `routable: false`: not offered to the SQL
  router) and `contracts`, read as `kb_reader`. Columns come from the `graph:` block in `client.yaml`. Component →
  supplier uses 3 whole-word rules (spec names the supplier; code in scope; part code + name word in scope).
- **M8 eval:** faithfulness judge sees `Answer.evidence` (the numbered passages, or the SQL query + rows). Judge errors
  are counted apart. `--no-cache` skips cache reads for the pipeline only (judges stay cached).
- **Hidden reasoning budget:** Nemotron sometimes spends all `max_tokens` on reasoning and returns nothing
  (`finish_reason: length`). Extraction and faithfulness retry once with reasoning off (`*_retry_options`).
- **Windows:** call the API on `127.0.0.1`, not `localhost` (IPv6 first costs ~2 s per request).
- **M10 deploy:** one EC2 (Graviton t4g.xlarge, Mumbai) runs `docker-compose.prod.yml`; only Caddy has ports
  (80/443). Caddy = Let's Encrypt HTTPS. M12 replaced its basic auth with the app's own sign-in (see M12 below).
  Server settings live in `.env.prod` on the laptop (copied as the server's `.env`); `DEPLOY_*` in the laptop `.env`.
  Uploads, cache and eval results are host folders (`~/org-intel/data`, `eval/results`) mounted into the API.
  Resources are tagged `project=org-intel`; the same AWS account also runs other systems (school-os, nimbusiq): never touch those.
  The IAM user `softneurons` has `AmazonEC2FullAccess` only.
- **M12 accounts:** users, sessions, chats and messages live in Postgres schema `app` (owned by `kb_app`;
  `kb_reader`, which runs generated SQL, has no access). The role decides the access level on the server; admins
  may only "view as" a lower level. `X-API-Key` = a system caller for scripts and eval (never saved as a chat).
  `/classic` (Streamlit) is admin-only because it calls the API with that key.
- **Claude Code permissions:** `.claude/settings.json` blocks reading `.env` but allows `.env.example`.

## Owner to-do
1. Set `API_KEY` in `.env` to a long random string (every endpoint except `/health` needs it).
2. Ask 10 questions by hand (`docs/explain/M4.md`, "Your task").
3. Read the M5 scorecard; check 3 "Not right" items against the PDFs (`docs/explain/M5.md`).
4. Review M2 output (see `docs/explain/M2.md`, "Your task").
5. Decide whether to chase the Q27/Q18 "context fact" gap (`docs/explain/M6.md`, "Round 2").
6. Record the first demo video (script in `docs/explain/M7.md`).
7. AWS: set a budget alert (Billing → Budgets, e.g. $30/month); **stop the instance** when nobody is testing (`deploy/README.md` §9).
8. Send testers the link and the tester login from `.env.logins` (password in a separate message). Since M12, add more
   people on Admin → People.

## Setting up a new laptop
```powershell
git clone https://github.com/insync360/org-intel.git
cd org-intel
copy .env.example .env      # then fill in the NVIDIA key and passwords
./dev.ps1 install
./dev.ps1 samples           # data/ is not in git: regenerate the PDFs
./dev.ps1 test
./dev.ps1 up; ./dev.ps1 db-setup  # db-setup: the app's own Postgres login (M8), once
./dev.ps1 ingest                  # ~7 min first time (summaries + facts + embeddings)
```
Then open Claude Code in the folder and say: "Read docs/HANDOFF.md." and name the next milestone.

## Working on two laptops
Since 2026-12-08 development continues on laptop 2 (laptop 1 is unavailable). Both push to the same GitHub `main`.
- **`git pull` before you start, `git push` when you stop.** Never work on both laptops at the same time.
- **Secrets never go through git:** `.env`, `.env.prod`, `.env.logins` and the `.pem` key move by hand (USB or a
  password manager), or are made new.
- **Each laptop has its own local secrets.** Laptop 2's `.env` was generated with random local database passwords and
  `API_KEY`; its admin account was made with `./dev.ps1 users add <name> --role Administrator` (the `LOGIN_*_HASH`
  lines stay empty, so no password sits in a file).
- **Deploying waits** until server access is back on this laptop: the `.pem` key and `.env.prod`, plus `DEPLOY_*` in
  `.env`. Until then, M12's last box (deploy and check on the server) stays open.
- **Port clash on laptop 2:** native Windows Postgres services already use 5432 (and 5433), so the app reached them
  instead of Docker's Postgres ("password authentication failed"). Fix: `POSTGRES_PORT=15432` in `.env`; docker-compose
  and the app both read it.
- **Cache:** `data/cache` is not in git. A fresh laptop makes every ingest and eval call new (and LLM-made facts and
  summaries can come out slightly different), so compare scorecards with that in mind.
