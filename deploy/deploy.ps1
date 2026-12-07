# The laptop side of ./dev.ps1 deploy (M10). Uses Windows' built-in ssh and scp.
#   ./dev.ps1 deploy init           first time: Docker, clone, .env, samples + cache, db roles, ingest, start
#   ./dev.ps1 deploy                update: git pull on the server, rebuild, restart, wait for health, print the link
#   ./dev.ps1 deploy env            upload .env.prod as the server's .env again, then restart
#   ./dev.ps1 deploy status         containers, memory, disk
#   ./dev.ps1 deploy logs [service] last 200 log lines (api, caddy, streamlit, milvus, postgres, neo4j ...)
#   ./dev.ps1 deploy backup         Postgres dump + eval/results + data/uploads -> backups/<date-time>/ on this laptop
#   ./dev.ps1 deploy hash           make a bcrypt hash for a login password (for LOGIN_*_HASH)
#   ./dev.ps1 deploy remove <file>  take one document (e.g. a test upload) out of the server's knowledge base
#
# Server address and key come from DEPLOY_HOST, DEPLOY_USER, DEPLOY_KEY_PATH and DEPLOY_DIR in .env. Only those
# four names are read from .env, and their values are never printed. .env.prod is copied, never read.

param(
    [Parameter(Position = 0)][string]$Action = "update",
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)

$ErrorActionPreference = "Stop"
# Docker and ssh write progress to stderr. Windows PowerShell 5.1 can turn that text into errors (e.g. when the
# output is captured with 2>&1), so native commands below run with "Continue" and are judged by their exit code.
function Invoke-Native([scriptblock]$Block) {
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $Block 2>&1 | ForEach-Object { "$_" } } finally { $ErrorActionPreference = $saved }
}
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root

function Get-DeploySetting([string]$Name, [string]$Default = "") {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if (-not $value -and (Test-Path ".env")) {
        $line = Select-String -Path ".env" -Pattern "^\s*$Name\s*=" | Select-Object -Last 1
        if ($line) { $value = ($line.Line -split "=", 2)[1].Trim().Trim('"').Trim("'") }
    }
    if (-not $value) { $value = $Default }
    if (-not $value) { throw "Set $Name in .env (see .env.example and deploy/README.md)" }
    return $value
}

if (-not $Action) { $Action = "update" }  # dev.ps1 passes an empty word when there is none
if ($Action -notin @("init", "update", "env", "status", "logs", "backup", "hash", "remove")) {
    Get-Content $PSCommandPath | Select-Object -Skip 1 -First 9
    exit 1
}

if ($Action -eq "hash") {
    Write-Host "Type the password twice. Paste the hash into .env.prod in single quotes, e.g. LOGIN_TESTER_HASH='`$2a`$14`$...'"
    docker run --rm -it caddy:2-alpine caddy hash-password
    exit $LASTEXITCODE
}

$HostName = Get-DeploySetting "DEPLOY_HOST"
$User = Get-DeploySetting "DEPLOY_USER" "ubuntu"
$Key = Get-DeploySetting "DEPLOY_KEY_PATH"
$Dir = Get-DeploySetting "DEPLOY_DIR" "org-intel"
if (-not (Test-Path $Key)) { throw "DEPLOY_KEY_PATH in .env points to a file that doesn't exist" }

$Target = "$User@$HostName"
$SshOpts = @("-i", $Key, "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=30")

function Invoke-Remote([string]$Command) {
    Invoke-Native { ssh @SshOpts $Target $Command }
    if ($LASTEXITCODE -ne 0) { throw "Server command failed (exit $LASTEXITCODE): $Command" }
}

function Invoke-Server([string]$Step) { Invoke-Remote "cd '$Dir' && bash deploy/server.sh $Step" }

function Copy-ToServer([string[]]$Paths, [string]$Destination) {
    Invoke-Native { scp @SshOpts -r -q @Paths "${Target}:$Destination" }
    if ($LASTEXITCODE -ne 0) { throw "Upload failed: $($Paths -join ', ')" }
}

function Copy-FromServer([string]$Source, [string]$Destination) {
    Invoke-Native { scp @SshOpts -r -q "${Target}:$Source" $Destination }
    if ($LASTEXITCODE -ne 0) { throw "Download failed: $Source" }
}

function Send-Env {
    if (-not (Test-Path ".env.prod")) { throw "Make .env.prod first (the server's settings; see deploy/README.md step 5)" }
    Copy-ToServer @(".env.prod") "$Dir/.env"
    Invoke-Remote "chmod 600 '$Dir/.env'"
    Write-Host "Uploaded .env.prod as the server's .env"
}

function Assert-Pushed {
    Invoke-Native { git fetch -q origin } | Out-Null
    $local = git rev-parse HEAD
    $remote = git rev-parse origin/main
    if ($local -ne $remote) {
        Write-Warning "Your HEAD is not origin/main: the server deploys what is on GitHub's main. Push first if you meant to ship it."
    }
}

switch ($Action) {
    "init" {
        Assert-Pushed
        $repo = git remote get-url origin
        Write-Host "== git on the server: clone (or pull) $repo"
        Invoke-Remote "if [ -d '$Dir/.git' ]; then cd '$Dir' && git pull --ff-only; else git clone '$repo' '$Dir'; fi"
        Write-Host "== Docker"
        Invoke-Server "install-docker"
        Write-Host "== settings"
        Send-Env
        Write-Host "== documents and the NVIDIA cache (the first ingest then makes no new model calls)"
        $bundle = Join-Path $env:TEMP "org-intel-data.tgz"
        Invoke-Native { tar -czf $bundle data/samples data/cache }   # Windows' built-in tar: one upload, not 250
        if ($LASTEXITCODE -ne 0) { throw "Could not pack data/samples and data/cache" }
        Copy-ToServer @($bundle) "/tmp/org-intel-data.tgz"
        Remove-Item $bundle
        Invoke-Remote "cd '$Dir' && mkdir -p data/uploads && tar -xzf /tmp/org-intel-data.tgz && rm /tmp/org-intel-data.tgz"
        Invoke-Server "first-start"
    }
    "update" { Assert-Pushed; Invoke-Server "update" }
    "env"    { Send-Env; Invoke-Server "restart" }
    "status" { Invoke-Server "status" }
    "logs"   { Invoke-Server "logs $($Rest -join ' ')" }
    "backup" {
        $stamp = Get-Date -Format "yyyy-MM-dd-HHmm"
        $dest = Join-Path "backups" $stamp
        New-Item -ItemType Directory -Force $dest | Out-Null
        Invoke-Server "backup $stamp"
        Copy-FromServer "$Dir/backups/postgres-$stamp.sql.gz" $dest
        Copy-FromServer "$Dir/eval/results" $dest
        Copy-FromServer "$Dir/data/uploads" $dest
        Write-Host "Backup saved in $dest (Postgres dump, eval/results, uploads). Milvus is rebuilt by re-ingesting."
    }
    "remove" {
        $file = "$($Rest | Select-Object -First 1)"
        if ($file -notmatch '^[A-Za-z0-9._-]+$') { throw "Give the file name as the register shows it, e.g. ./dev.ps1 deploy remove SOP-QA-009.pdf" }
        Invoke-Server "remove $file"
    }
    default {
        Get-Content $PSCommandPath | Select-Object -Skip 1 -First 9
        exit 1
    }
}
