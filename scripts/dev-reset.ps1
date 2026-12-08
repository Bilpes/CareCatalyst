# CareCatalyst — RESET (Windows PowerShell). DELETES ALL LOCAL DATA.
# Stops the stack and removes Docker volumes (SQL Server, Qdrant, documents).
# The .env file is kept; delete it manually to regenerate credentials.

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

Write-Host "This will DELETE all CareCatalyst local data:" -ForegroundColor Yellow
Write-Host "  SQL Server database, Qdrant collections, uploaded documents, logs."
$answer = Read-Host "Type DELETE to continue"
if ($answer -ne "DELETE") {
    Write-Host "Cancelled. Nothing was deleted." -ForegroundColor Green
    exit 0
}
docker compose down -v
Write-Host "Reset complete. Start fresh with .\scripts\first-run.ps1" -ForegroundColor Green
