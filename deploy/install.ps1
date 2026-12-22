<#
.SYNOPSIS
  Installs / starts PackFlow from a deployment bundle (run it inside the bundle folder).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1
#>
[CmdletBinding()]
param([int] $TimeoutSeconds = 120, [switch] $NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

cmd /c "docker info >nul 2>&1"
if ($LASTEXITCODE -ne 0) { throw 'Docker is not running. Install/start Docker Desktop (virtualization must be enabled in BIOS) and retry.' }

if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Warning '.env created from .env.example. Fill in CLERK_PUBLISHABLE_KEY, CLERK_SECRET_KEY, AUTH_APP_URL and CLERK_AUTHORIZED_PARTIES, then run this script again.'
    notepad .env
    exit 1
}

if (Test-Path packflow-image.tar) {
    Write-Host '==> Loading Docker image' -ForegroundColor Cyan
    docker load -i packflow-image.tar
    if ($LASTEXITCODE -ne 0) { throw 'docker load failed' }
}

$hasVolume = $false
cmd /c "docker volume inspect packflow_packflow-data >nul 2>&1"
if ($LASTEXITCODE -eq 0) { $hasVolume = $true }
if ($hasVolume) {
    Write-Host 'Existing data volume found: its database is kept (seed\packflow.db is NOT applied).' -ForegroundColor Yellow
} elseif (Test-Path seed\packflow.db) {
    Write-Host 'First install: the database in seed\packflow.db will be restored.' -ForegroundColor Cyan
}

Write-Host '==> Starting PackFlow' -ForegroundColor Cyan
docker compose up -d --no-build
if ($LASTEXITCODE -ne 0) { throw 'docker compose up failed' }

$port = 10000
$line = Select-String -Path .env -Pattern '^\s*PACKFLOW_PORT\s*=\s*(\d+)' | Select-Object -First 1
if ($line) { $port = [int]$line.Matches[0].Groups[1].Value }
$url = "http://localhost:$port"

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
do {
    Start-Sleep -Seconds 3
    try { $ok = (Invoke-WebRequest "$url/api/health" -UseBasicParsing -TimeoutSec 4).StatusCode -eq 200 } catch { $ok = $false }
} until ($ok -or (Get-Date) -gt $deadline)

if ($ok) {
    Write-Host "PackFlow is running: $url" -ForegroundColor Green
    if (-not $NoBrowser) { Start-Process $url }
} else {
    docker compose logs --tail 50 app
    throw "PackFlow did not become healthy within $TimeoutSeconds s (logs above)."
}
