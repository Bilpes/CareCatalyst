# CareCatalyst — FIRST-TIME setup (Windows PowerShell, Docker Desktop/WSL2).
# Run once from the repository root:
#   powershell -ExecutionPolicy Bypass -File .\scripts\first-run.ps1
#
# What it does:
#   1. Checks Docker is running
#   2. Creates .env with freshly generated local secrets (never committed)
#   3. Builds and starts the stack (SQL Server, Qdrant, API, frontend)
#   4. Waits until /health/ready passes
#   5. Prints the URLs and the seeded admin login
#
# Daily use after this: .\scripts\dev-up.ps1 (see README).

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function New-RandomSecret([int]$length = 40) {
    $bytes = New-Object byte[] $length
    [System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace("+", "A").Replace("/", "B")
}

function Test-Docker {
    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Docker is not running. Start Docker Desktop, then re-run this script." -ForegroundColor Red
        exit 1
    }
}

function Wait-Ready([int]$timeoutSeconds = 300) {
    $deadline = (Get-Date).AddSeconds($timeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri "http://localhost:8000/health/ready" -UseBasicParsing -TimeoutSec 3
            if ($response.StatusCode -eq 200) { return $true }
        } catch { Start-Sleep -Seconds 3 }
    }
    return $false
}

Write-Host "== CareCatalyst first-time setup ==" -ForegroundColor Cyan
Test-Docker

if (Test-Path .env) {
    Write-Host ".env already exists — keeping it. (Delete it and re-run to regenerate everything, which also resets credentials.)" -ForegroundColor Yellow
} else {
    Write-Host "Generating .env with fresh local secrets..."
    $saPassword   = "Cc!" + (New-RandomSecret 20)
    $appPassword  = "Cc!" + (New-RandomSecret 20)
    $migPassword  = "Cc!" + (New-RandomSecret 20)
    $sessionKey   = New-RandomSecret 48
    $adminPass    = "Admin-" + (New-RandomSecret 14) + "9!"

    $env = Get-Content .env.example -Raw
    $env = $env -replace "MSSQL_SA_PASSWORD=.*", "MSSQL_SA_PASSWORD=$saPassword"
    $env = $env -replace "SQLSERVER_PASSWORD=.*", "SQLSERVER_PASSWORD=$appPassword"
    $env = $env -replace "SQLSERVER_MIGRATE_PASSWORD=.*", "SQLSERVER_MIGRATE_PASSWORD=$migPassword"
    $env = $env -replace "APP_SESSION_SECRET=.*", "APP_SESSION_SECRET=$sessionKey"
    $env = $env -replace "CC_ADMIN_INITIAL_PASSWORD=.*", "CC_ADMIN_INITIAL_PASSWORD=$adminPass"
    Set-Content -Path .env -Value $env -NoNewline
    Write-Host ".env created (add it to your personal backups; it is git-ignored)." -ForegroundColor Green
}

Write-Host "Building and starting the stack (first build takes several minutes)..." -ForegroundColor Cyan
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { Write-Host "docker compose up failed. See the troubleshooting section in README / docs/runbooks/local-dev.md." -ForegroundColor Red; exit 1 }

Write-Host "Waiting for the API to become healthy..."
if (-not (Wait-Ready)) {
    Write-Host "API did not become healthy in time. Inspect: docker compose logs -f api migrator" -ForegroundColor Red
    exit 1
}

$adminEmail    = (Select-String -Path .env -Pattern "^CC_ADMIN_EMAIL=(.+)$").Matches.Groups[1].Value
$adminPassword = (Select-String -Path .env -Pattern "^CC_ADMIN_INITIAL_PASSWORD=(.+)$").Matches.Groups[1].Value

Write-Host ""
Write-Host "== CareCatalyst is up ==" -ForegroundColor Green
Write-Host "  Web UI:        http://localhost:3000"
Write-Host "  API health:    http://localhost:8000/health"
Write-Host "  Admin login:   $adminEmail"
Write-Host "  Admin password: (stored in .env as CC_ADMIN_INITIAL_PASSWORD)"
Write-Host ""
Write-Host "Next steps:"
Write-Host "  1. Open http://localhost:3000 and log in with the admin credentials."
Write-Host "  2. Create team members via Admin > Users (each gets a role)."
Write-Host "  3. Create your first opportunity and upload an RFP."
Write-Host "  4. Optional: enable the local LLM: docker compose --profile llm up -d ollama"
Write-Host "     then set OLLAMA_MODEL in .env and LLM_DEFAULT_PROVIDER=ollama (see README)."
Write-Host "  5. Run a smoke test any time: .\scripts\smoke.ps1"
