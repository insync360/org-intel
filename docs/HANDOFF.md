# Handoff: where the build stands

Read this first when continuing on a new machine or in a new Claude Code session.
Then read `CLAUDE.md`, `docs/plan.md` and the latest `docs/explain/M*.md`.

## Status (2026-12-05)
| Milestone | State |
|---|---|
| M0 Skeleton | Done. Verified on Docker Desktop: all three databases healthy, integration tests pass. MinIO removed (see below) |
| M1 NVIDIA clients | Done. Verified 5/5 models working + second run served from cache |
| M2 Synthetic dataset | Done. 22 PDFs + `eval/golden.yaml` (40 questions). Owner review of 5 docs / 10 questions pending |
| M3 Ingestion v1 | Built: 22 samples → 92 chunks, latest flags and re-run skipping verified on real Milvus (stand-in embedder). **Pending:** owner adds `NVIDIA_API_KEY` to `.env` and runs `./dev.ps1 ingest` twice |
| M4 Query v1 | **Next** |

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
- **Claude Code permissions:** `.claude/settings.json` blocks reading `.env` but allows `.env.example`.

## Owner to-do
1. Paste the NVIDIA key into `.env` (`NVIDIA_API_KEY=`), then `./dev.ps1 smoke`.
2. `./dev.ps1 ingest` twice (2nd run: all skipped). See `docs/explain/M3.md`, "What to test by hand".
3. Review M2 output (see `docs/explain/M2.md`, "Your task").

## Setting up a new laptop
```powershell
git clone https://github.com/insync360/org-intel.git
cd org-intel
copy .env.example .env      # then fill in the NVIDIA key and passwords
./dev.ps1 install
./dev.ps1 samples           # data/ is not in git: regenerate the PDFs
./dev.ps1 test
```
Then open Claude Code in the folder and say: "Read docs/HANDOFF.md. Plan M4."
