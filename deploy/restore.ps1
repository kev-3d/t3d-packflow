<#
.SYNOPSIS
  Replaces the PackFlow database in the Docker volume with a backup file.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\restore.ps1 .\packflow-backup-20261127.db
#>
[CmdletBinding()]
param([Parameter(Mandatory)] [string] $BackupFile)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$file = (Resolve-Path $BackupFile).Path

Write-Host '==> Stopping PackFlow' -ForegroundColor Cyan
docker compose stop app
# Copy as the image's own user (uid 10001) so the app can keep writing to the database
# (a plain "docker cp" leaves the file owned by root and the app read-only). Copy to a temp
# file and rename it: the rename succeeds even if the old file belongs to another user.
Write-Host "==> Restoring $file" -ForegroundColor Cyan
docker run --rm --entrypoint sh -v packflow_packflow-data:/app/data -v "${file}:/in/backup.db:ro" packflow:latest -c `
    'cp /in/backup.db /app/data/.restore.db && mv -f /app/data/.restore.db /app/data/packflow.db && rm -f /app/data/packflow.db-journal /app/data/packflow.db-wal /app/data/packflow.db-shm'
if ($LASTEXITCODE -ne 0) { throw 'Restore failed; the previous database was left in place.' }
Write-Host '==> Starting PackFlow' -ForegroundColor Cyan
docker compose start app
Write-Host 'Done.' -ForegroundColor Green
