# CareCatalyst — DAILY RUN (Windows PowerShell).
# Starts the stack (or reuses already-running containers) and waits until the
# API is healthy. Data persists in Docker volumes; nothing is reset.

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path .env)) {
    Write-Host ".env not found. Run .\scripts\first-run.ps1 first (one-time setup)." -ForegroundColor Red
    exit 1
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker is not running. Start Docker Desktop first." -ForegroundColor Red
    exit 1
}

docker compose up -d
if ($LASTEXITCODE -ne 0) { exit 1 }

$deadline = (Get-Date).AddSeconds(180)
while ((Get-Date) -lt $deadline) {
    try {
        if ((Invoke-WebRequest -Uri "http://localhost:8000/health/ready" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) {
            Write-Host "== CareCatalyst is ready ==" -ForegroundColor Green
            Write-Host "  Web UI:     http://localhost:3000"
            Write-Host "  API health: http://localhost:8000/health"
            exit 0
        }
    } catch { Start-Sleep -Seconds 3 }
}
Write-Host "API not healthy yet. Check: docker compose ps; docker compose logs -f api" -ForegroundColor Red
exit 1
