# Runbook — local development & operations (Phase 0+1)

## One-command startup paths

| Situation | Command |
|---|---|
| First time on this machine | `.\scripts\first-run.ps1` (or `bash scripts/first-run.sh`) |
| Every later day | `.\scripts\dev-up.ps1` |
| Rebuild after code changes | `docker compose up -d --build` |
| Verify the running stack | `.\scripts\smoke.ps1` |
| Stop (data kept) | `docker compose stop` |
| Full reset (DELETES data) | `.\scripts\dev-reset.ps1` |

## WSL2 memory tuning (16 GB laptop)

Docker Desktop's WSL2 VM can consume most system RAM by default. Cap it by
creating `C:\Users\<you>\.wslconfig`:

```ini
[wsl2]
memory=8GB
processors=4
swap=8GB
```

Then restart WSL (`wsl --shutdown`) and Docker Desktop. The compose file
already caps containers (SQL Server 3 GB, API 768 MB, Qdrant 512 MB,
frontend 256 MB; Ollama only runs when the `llm` profile is on).

## Troubleshooting

### `docker compose up` — migrator exits non-zero
The one-shot `migrator` creates the database/logins, runs migrations and
seeds. If it fails, nothing else starts by design.

```powershell
docker compose logs migrator
```

Common causes: `.env` placeholders not replaced (run first-run script);
SQL Server still initialising (wait, then `docker compose up -d` again);
weak SA password (SQL Server requires 8+ chars with 3 of 4 categories).

### SQL Server container keeps restarting
Check the SA password complexity and `docker compose logs sqlserver`. The
2022 image needs ~2 GB free inside its 3 GB cap; close memory-heavy apps or
raise the cap if you have headroom.

### API healthy but frontend shows "Failed to fetch"
The frontend calls `http://localhost:8000` by default. If you changed the
API port, rebuild with the new URL:
`docker compose build --build-arg NEXT_PUBLIC_API_URL=http://localhost:8001 frontend`.

### `first-run.ps1` fails on `-Form` or `Invoke-RestMethod`
The scripts target PowerShell 7+ (`pwsh`). Install PowerShell 7, or run the
`.sh` variants inside WSL2.

### Ports already in use
Compose binds only 127.0.0.1 for 3000/8000/1433/6333. Free the port or
edit the left-hand side of the port mapping in `docker-compose.yml`.

### Database locked / weird state during development
```powershell
docker compose down -v   # WARNING: deletes ALL local data
.\scripts\first-run.ps1
```

## Backup and restore (tested procedures)

**Backup**: stop writers, dump the database and copy the volumes:

```powershell
docker compose stop api
docker compose exec sqlserver /opt/mssql-tools18/bin/sqlcmd -C -S localhost `
  -U sa -P $env:MSSQL_SA_PASSWORD -Q "BACKUP DATABASE [CareCatalyst] TO DISK='/var/opt/mssql/backup.bak'"
docker compose cp sqlserver:/var/opt/mssql/backup.bak .\backup.bak
docker run --rm -v carecatalyst_documents:/data -v ${PWD}:/out alpine `
  tar czf /out/documents-backup.tgz -C /data .
docker compose start api
```

**Restore**: reverse the copy, then
`RESTORE DATABASE [CareCatalyst] FROM DISK='/var/opt/mssql/backup.bak' WITH REPLACE`.
A backup that has not been restored is not a proven backup — test restores
periodically (blueprint v1.1 section 8).

## Where things live

- Database state: `sqlserver_data` volume · vectors: `qdrant_data` volume
- Uploaded originals: `carecatalyst_documents` volume (immutable writes)
- Logs (JSON + rotation): `carecatalyst_logs` volume (`/data/logs/app.log`)
- Secrets: `.env` only — never committed, never in images
- Audit trail: `audit.audit_events` (append-only)

## Fail-safe behaviours to expect

- Missing/invalid configuration → the API prints exactly what is missing and
  refuses to start (fail closed).
- No approval policy for an action → approval requests are refused.
- Provider down for `public` data → policy-compliant fallback (mock); for
  confidential data → the call fails, it never drifts to an external API.
- Tampered stored file → the ingestion job retries, then fails loudly with
  the checksum mismatch; the document stays `uploaded`, never "parsed".
