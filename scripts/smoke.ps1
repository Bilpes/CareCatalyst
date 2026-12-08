# CareCatalyst — SMOKE TEST (Windows PowerShell).
# Verifies the running stack end-to-end against the API:
#   health -> login (admin) -> create opportunity -> upload SYNTHETIC test PDF
#   -> verify the ingestion job reaches "pending parsing" -> cleanup.
# Credentials are read from .env (created by first-run).

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path .env)) {
    Write-Host ".env not found. Run .\scripts\first-run.ps1 first." -ForegroundColor Red
    exit 1
}

$Api = $env:CC_API_URL; if (-not $Api) { $Api = "http://localhost:8000" }
$Email    = (Select-String -Path .env -Pattern "^CC_ADMIN_EMAIL=(.+)$").Matches.Groups[1].Value
$Password = (Select-String -Path .env -Pattern "^CC_ADMIN_INITIAL_PASSWORD=(.+)$").Matches.Groups[1].Value

function Fail($step) {
    Write-Host "SMOKE TEST FAILED at: $step" -ForegroundColor Red
    exit 1
}

# 1. Health
try { $health = Invoke-RestMethod "$Api/health/ready" -TimeoutSec 5 } catch { Fail "health/ready" }
if ($health.status -ne "ok") { Fail "health/ready status" }

# 2. Login
$session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$loginBody = @{ email = $Email; password = $Password } | ConvertTo-Json
try {
    Invoke-RestMethod -Uri "$Api/api/auth/login" -Method Post -Body $loginBody `
        -ContentType "application/json" -WebSession $session -TimeoutSec 10 | Out-Null
} catch { Fail "admin login (is CC_ADMIN_INITIAL_PASSWORD in .env up to date?)" }

# 3. Create opportunity
$suffix = Get-Random -Maximum 999999
$oppBody = @{
    title       = "Smoke test opportunity $suffix"
    client_name = "Smoke Test Client"
    description = "SYNTHETIC / TEST DATA — created by scripts/smoke.ps1; safe to delete."
} | ConvertTo-Json
$opp = Invoke-RestMethod -Uri "$Api/api/opportunities" -Method Post -Body $oppBody `
    -ContentType "application/json" -WebSession $session -TimeoutSec 10
if (-not $opp.id) { Fail "create opportunity" }

# 4. Upload a synthetic PDF (SYNTHETIC / TEST DATA)
$pdfFile = New-TemporaryFile
[IO.File]::WriteAllBytes($pdfFile.FullName, [Text.Encoding]::ASCII.GetBytes(
    "%PDF-1.4`n1 0 obj<<>>endobj`ntrailer<<>>`n%%EOF`n"))
try {
    $doc = Invoke-RestMethod -Uri "$Api/api/opportunities/$($opp.id)/documents" `
        -Method Post -Form @{ file = Get-Item $pdfFile.FullName } -WebSession $session -TimeoutSec 15
} catch { Fail "upload document" }
if (-not $doc.document.id) { Fail "upload response shape" }

# 5. Wait for the ingestion job to mark the document pending parsing
$deadline = (Get-Date).AddSeconds(30)
$status = ""
while ((Get-Date) -lt $deadline) {
    $job = Invoke-RestMethod -Uri "$Api/api/jobs/$($doc.job_id)" -WebSession $session -TimeoutSec 5
    $status = $job.status
    if ($job.status -eq "completed") { break }
    Start-Sleep -Milliseconds 500
}
if ($status -ne "completed") { Fail "ingestion job completed (got '$status')" }

$document = Invoke-RestMethod -Uri "$Api/api/documents/$($doc.document.id)" -WebSession $session -TimeoutSec 5
if ($document.extraction_status -ne "pending_parsing") { Fail "document pending_parsing (got '$($document.extraction_status)')" }

# 6. Cleanup: archive the smoke opportunity
try {
    Invoke-RestMethod -Uri "$Api/api/opportunities/$($opp.id)/transitions" -Method Post `
        -Body (@{ to_stage = "Archived" } | ConvertTo-Json) -ContentType "application/json" `
        -WebSession $session -TimeoutSec 5 | Out-Null
} catch { <# cleanup is best-effort; smoke still passes #> }
Remove-Item $pdfFile.FullName -ErrorAction SilentlyContinue

Write-Host "SMOKE TEST PASSED: health, auth, opportunity, upload, ingestion job, honest 'pending parsing' status." -ForegroundColor Green
