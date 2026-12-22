<#
.SYNOPSIS
  Builds a self-contained PackFlow deployment bundle for another computer:
  the Docker image, the database, docker-compose.yml, .env template and installer.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy\export.ps1
  # Database taken from backend\data\packflow.db (local, non-Docker runs)

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy\export.ps1 -From volume -IncludeEnv -Zip
  # Database taken from the running Docker stack's volume; also copies .env (secrets!) and zips it.
#>
[CmdletBinding()]
param(
    # Where the database comes from: 'local' = backend\data\packflow.db, 'volume' = Docker volume packflow_packflow-data.
    [ValidateSet('local', 'volume')] [string] $From = 'local',
    # Copy the real .env (contains Clerk/SMTP/Slack secrets). Otherwise only .env.example is shipped.
    [switch] $IncludeEnv,
    # Also produce dist\packflow-bundle.zip.
    [switch] $Zip,
    [string] $OutDir = 'dist\packflow-bundle'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
$image = 'packflow:latest'

function Invoke-Checked([string] $what, [scriptblock] $cmd) {
    Write-Host "==> $what" -ForegroundColor Cyan
    & $cmd
    if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" }
}

cmd /c "docker info >nul 2>&1"
if ($LASTEXITCODE -ne 0) { throw 'Docker is not running. Start Docker Desktop and retry.' }

Invoke-Checked 'Building image' { docker compose build app }

$out = Join-Path $repo $OutDir
# Empty (rather than delete) the folder, so an Explorer/terminal window open in it does not block the export.
if (Test-Path $out) { Get-ChildItem -Force $out | Remove-Item -Recurse -Force }
New-Item -ItemType Directory -Force (Join-Path $out 'seed') | Out-Null

# Consistent copy through SQLite's online backup API (safe even while the app is running),
# followed by an integrity check. Runs inside the image, so no Python is needed on the host.
if ($From -eq 'local') {
    $src = Join-Path $repo 'backend\data'
    if (-not (Test-Path (Join-Path $src 'packflow.db'))) { throw "Database not found: $src\packflow.db" }
    $srcMount = "${src}:/src:ro"
} else {
    cmd /c "docker volume inspect packflow_packflow-data >nul 2>&1"
    if ($LASTEXITCODE -ne 0) { throw 'Docker volume packflow_packflow-data does not exist.' }
    $srcMount = 'packflow_packflow-data:/src:ro'
}
Invoke-Checked "Copying database ($From)" {
    docker run --rm --user 0 --entrypoint python -v $srcMount -v "$(Join-Path $out 'seed'):/out" `
        -v "$(Join-Path $repo 'deploy'):/deploy:ro" $image /deploy/backup_db.py /src/packflow.db /out/packflow.db
}

Invoke-Checked 'Saving image (this takes a minute)' { docker save -o (Join-Path $out 'packflow-image.tar') $image }

Copy-Item docker-compose.yml, .env.example $out
Copy-Item deploy\install.ps1, deploy\restore.ps1 $out
Copy-Item docs\DOCKER.md (Join-Path $out 'README.md')
if ($IncludeEnv) {
    if (-not (Test-Path .env)) { throw '.env not found' }
    Copy-Item .env $out
    Write-Warning 'The bundle contains .env with secrets (Clerk, SMTP, Slack). Transfer it privately.'
}

if ($Zip) {
    $zipPath = "$out.zip"
    if (Test-Path $zipPath) { Remove-Item -Force $zipPath }
    Write-Host '==> Compressing bundle' -ForegroundColor Cyan
    Compress-Archive -Path (Join-Path $out '*') -DestinationPath $zipPath
    Write-Host "Bundle: $zipPath" -ForegroundColor Green
}
Write-Host "Bundle ready: $out" -ForegroundColor Green
Write-Warning 'The bundle includes the real database (clients, orders, users). Share it only through a private channel.'
