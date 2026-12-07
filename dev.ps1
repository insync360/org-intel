# Shortcuts for org-intel.  Usage:  ./dev.ps1 <command>
#   up        start the databases and wait until they are healthy
#   down      stop the databases (data is kept in Docker volumes)
#   db-setup  create the app's Postgres login role (not a superuser); run once after 'up'
#   run       start the API on http://localhost:8000  (Ctrl+C to stop)
#   test      run unit tests (no databases needed)
#   test-all  run all tests, including ones that need the databases (run 'up' first)
#   install   create .venv and install the project
#   smoke     one call per NVIDIA model (add --models to list catalog IDs)
#   samples   regenerate the synthetic PDFs (data/samples) and eval/golden.yaml
#   users     who can sign in (M12): users [list|add <name> --role R|password <name>|role <name> R|disable|enable]
#   ingest    ingest data/samples into Milvus + Postgres (or: ./dev.ps1 ingest <folder> [--rebuild])
#   ask       ask a question: ./dev.ps1 ask "What is the torque for HX-4421?" [--access confidential]
#   eval      run the golden questions -> eval/results/  [--ids Q01,Q17] [--no-judge] [--router on|off] [--memory on|off] [--no-cache]
#   eval-compare  compare two runs: ./dev.ps1 eval-compare <before.json> <after.json>
#   ui        the Streamlit demo page on http://localhost:8501 (start the API with 'run' in another terminal)
#   web-install  install the showcase web app's packages (web/, needs Node.js)
#   web       the showcase web app on http://127.0.0.1:5173 (start the API with 'run' in another terminal)
#   web-test  the web app's tests (no API needed)
#   web-build type-check and build the web app into web/dist
#   deploy    the AWS server (M10): deploy [init|env|status|logs|backup|hash|remove]; no word = update. See deploy/README.md

param(
    [Parameter(Position = 0)][string]$Command = "help",
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

switch ($Command) {
    "install"  { python -m venv .venv; & $Py -m pip install --upgrade pip; & $Py -m pip install -e ".[dev,ui]" }
    "up"       { docker compose up -d --wait }
    "down"     { docker compose down }
    "db-setup" { & $Py scripts\setup_db.py @Rest }
    "run"      { & $Py -m uvicorn org_intel.api.app:app --reload --port 8000 }
    "test"     { & $Py -m pytest }
    "test-all" { & $Py -m pytest -m "integration or not integration" }
    "smoke"    { & $Py scripts\smoke_nvidia.py @Rest }
    "samples"  { & $Py scripts\generate_samples.py @Rest }
    "users"    { & $Py scripts\users.py @Rest }
    "ingest"   { $a = @($Rest | Where-Object { $_ }); if (-not $a -or $a[0].StartsWith("--")) { $a = @("data\samples") + $a }; & $Py scripts\ingest.py @a }
    "ask"      { & $Py scripts\ask.py @Rest }
    "eval"     { & $Py scripts\evaluate.py @Rest }
    "eval-compare" { & $Py scripts\compare_runs.py @Rest }
    "ui"       { & $Py -m streamlit run src\org_intel\ui\app.py --server.headless true --browser.gatherUsageStats false @Rest }
    "web-install" { Push-Location web; npm install; Pop-Location }
    "web"      { Push-Location web; npm run dev; Pop-Location }
    "web-test" { Push-Location web; npm test; Pop-Location }
    "web-build" { Push-Location web; npm run build; Pop-Location }
    "deploy"   { & (Join-Path $PSScriptRoot "deploy\deploy.ps1") @Rest }
    default    { Get-Content $PSCommandPath | Select-Object -Skip 1 -First 20 }
}
exit $LASTEXITCODE
