# Handoff: where the build stands

Read this first when continuing on a new machine or in a new Claude Code session.
Then read `CLAUDE.md`, `docs/plan.md` and the latest `docs/explain/M*.md`.

## Status (2026-12-06)
| Milestone | State |
|---|---|
| M0 Skeleton | Done. Verified on Docker Desktop: all three databases healthy, integration tests pass. MinIO removed (see below) |
| M1 NVIDIA clients | Done. Verified 5/5 models working + second run served from cache |
| M2 Synthetic dataset | Done. 22 PDFs + `eval/golden.yaml` (40 questions). Owner review of 5 docs / 10 questions pending |
| M3 Ingestion v1 | Done. 22 samples → 92 chunks with NVIDIA embeddings (2048 dims) in 56 s; re-run skips all 22 with 0 API calls; only SOP-QA-001 Rev 1 and SPEC-HX-4421 Rev A are not latest |
| M4 Query v1 | Done. `/ask` + `./dev.ps1 ask`: answers cite doc/revision/page; all 5 unanswerable golden questions declined; right source in top 5 for 35/35 answerable. Owner: ask 10 questions by hand |
| M5 Evaluation | Done. `./dev.ps1 eval` → `eval/results/<date>.md`. Baseline 2026-12-06: 25/35 correct, 0 wrong, 4 false declines (visual ×2, negation, multi-hop), 5/5 correct declines |
| M6 Structured extraction + summaries | **Next.** Goal: better scores on numbers, negation, global_summary (compare with the M5 baseline) |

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
- **Claude Code permissions:** `.claude/settings.json` blocks reading `.env` but allows `.env.example`.

## Owner to-do
1. Set `API_KEY` in `.env` to a long random string (used by `POST /ask`).
2. Ask 10 questions by hand (`docs/explain/M4.md`, "Your task").
3. Read the M5 scorecard; check 3 "Not right" items against the PDFs (`docs/explain/M5.md`).
4. Review M2 output (see `docs/explain/M2.md`, "Your task").

## Setting up a new laptop
```powershell
git clone https://github.com/insync360/org-intel.git
cd org-intel
copy .env.example .env      # then fill in the NVIDIA key and passwords
./dev.ps1 install
./dev.ps1 samples           # data/ is not in git: regenerate the PDFs
./dev.ps1 test
```
Then open Claude Code in the folder and say: "Read docs/HANDOFF.md. Plan M6."
