# org-intel — Claude Code rules

Demo 1: an organisation-wide knowledge base for a manufacturing company. Employees ask questions in plain language and get correct, cited answers from all departments' documents.

Read these before planning anything:
- @docs/architecture.md: the 5 layers and how data flows
- @docs/plan.md: milestones; work only on the one the owner names

## How we work
1. One milestone at a time, from `docs/plan.md`.
2. Always start in plan mode. Explain the plan in simple language: the owner is learning and must understand every step. Wait for approval before writing code.
3. After building: run the tests, then write `docs/explain/<milestone>.md` (files changed, why, how to run, what to test by hand). Tick the milestone's boxes in `docs/plan.md`.
4. Tasks marked **OWNER WRITES** in the plan: create the file with TODO comments and failing tests only. Do not implement them. The owner writes them as part of his learning.
5. Commit at the end of each milestone with a clear message.

## Design rules
- One engine + a config per client. Settings live in `config/*.yaml` and `.env`. Never hardcode model names, URLs, paths or thresholds.
- Every future upgrade must be a component swap or config change, never a rewrite. Use small interfaces (ABC/Protocol) for extractors, chunkers, stores and model clients.
- The `Document`/chunk model carries full metadata from day one: department, doc_type, date, version, is_latest, access_level, source, page.
- Save every NVIDIA API response to `data/cache/` (keyed by a hash of the request) and reuse it. Retry with backoff on HTTP 429: the free tier allows about 40 requests per minute.
- Keep functions small, with type hints. Prefer clarity over cleverness.

## Secrets
- Secrets come only from `.env`, loaded through a settings class. Never read, print or log `.env` contents or key values. Never commit `.env`.
- When a new key is needed, add its name to `.env.example` and tell the owner.

## Stack
- Python 3.12, FastAPI, pydantic-settings, pytest, docker-compose
- Models via build.nvidia.com (OpenAI-compatible API); names in `.env.example`
- Milvus (dense + BM25 hybrid), Postgres, Neo4j, all in docker-compose

## Commands
All from the repo root in PowerShell (`./dev.ps1` with no argument lists them):
- `./dev.ps1 install`: create `.venv` and install the project (`pip install -e .[dev]`)
- `./dev.ps1 up` / `./dev.ps1 down`: start/stop Milvus, Postgres and Neo4j (docker-compose; waits until healthy)
- `./dev.ps1 db-setup`: create the app's Postgres login role `kb_app` (not a superuser) and the reader role; run once after the first `up`, and after changing `POSTGRES_APP_PASSWORD`
- `./dev.ps1 run`: API on http://localhost:8000 (health check: `/health`)
- `./dev.ps1 test`: unit tests (no databases needed)
- `./dev.ps1 test-all`: unit + `integration` tests (needs `up` first)
- `./dev.ps1 smoke`: one call per NVIDIA model with timing and cache status (`./dev.ps1 smoke --models` also lists catalog model IDs)
- `./dev.ps1 samples`: regenerate synthetic PDFs (`data/samples/`) and `eval/golden.yaml`
- `./dev.ps1 ingest`, `./dev.ps1 ask "<question>"`, `./dev.ps1 ui`: load documents, ask from the terminal, demo page
- `./dev.ps1 web-install` once, then `./dev.ps1 web`: the showcase web app on http://127.0.0.1:5173 (needs `run`); `./dev.ps1 web-test`, `./dev.ps1 web-build`
- `./dev.ps1 deploy [init|env|status|logs|backup|hash|remove <file>]`: the AWS server (M10; no word = update: git pull, rebuild, wait for health). Server address and key path from `DEPLOY_*` in `.env`; the server's settings are `.env.prod` (never read it). Guide: `deploy/README.md`. Production stack: `docker-compose.prod.yml` (only Caddy publishes ports)
- `./dev.ps1 eval [--golden eval/golden-manuals.yaml] [--ids Q01,Q48] [--no-judge] [--router on|off] [--memory on|off] [--no-cache]`: golden questions → `eval/results/` (`--no-cache`: real model calls, for latency p50/p95); `./dev.ps1 eval-compare <a.json> <b.json>`
