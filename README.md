# CareCatalyst — Phase 0+1 (local foundation + core platform)

AI-powered IT Business Operating System. This repository contains **Phase 0 +
Phase 1** of the build defined in the CareCatalyst Product Blueprint v1.1
(local-first edition):

- **Phase 0 — Local foundation**: Docker Compose stack (SQL Server Developer,
  Qdrant, FastAPI, Next.js), configuration validation that fails closed,
  migrations, least-privilege database logins, deterministic mock LLM,
  health checks, structured JSON logs.
- **Phase 1 — Core platform**: local authentication with server-side
  sessions, RBAC seeded with the blueprint's seven personas + platform admin,
  append-only audit trail, opportunity intake with the blueprint state
  machine, RFP/SOW upload with immutable storage + content-hash duplicate
  detection, an in-process background job runner, the first LangGraph
  workflow with durable checkpoints in SQL Server, and the fail-closed
  approval framework gating the `Submitted` stage.

> Phase 1 is deliberately honest about scope: uploaded documents are stored
> immutably and reported as **`pending parsing`** — text extraction, OCR,
> chunking and embeddings are Phase 2 (Document intelligence). Nothing
> pretends to be parsed before it is.

---

## What runs and what is mocked

| Integration | Mode | Notes |
|---|---|---|
| SQL Server | **live** | System of record (schemas: core, sales, requirements, architecture, talent, learning, delivery, demo, agents, approvals, knowledge, audit) |
| Qdrant | **live** | Collection created; functionally used from Phase 2 |
| File storage | **live** | Local Docker volume, immutable writes, SHA-256 checksums |
| LLM | **mock by default** | Deterministic, clearly labelled mock; switch to Ollama (see below) |
| Email | **mock** | Nothing is sent externally; company OAuth approval is a later phase |
| Voice | **disabled** | Optional in V1 per blueprint v1.1 |
| Demo factory | **disabled** | Requires sandbox threat model first (blueprint step 10) |

See `docs/mocked-vs-live.md` and the startup log — the API prints the
mocked/live status of every integration when it boots.

---

## First-time run (Windows, Docker Desktop / WSL2)

Prerequisites: **Docker Desktop** (WSL2 backend) running, ~6 GB free RAM, and
**PowerShell 7+** (`pwsh`). Windows PowerShell 5.1 users can run the `.sh`
scripts from WSL2 instead.

1. **Get the code** (skip if you already have it):

   ```powershell
   cd C:\Projects
   git clone https://github.com/Bilpes/CareCatalyst.git
   cd CareCatalyst
   ```

   If `C:\Projects\CareCatalyst` already exists and is empty, clone into it:
   `git clone https://github.com/Bilpes/CareCatalyst.git .`

2. **Run first-time setup** (generates `.env` with fresh local secrets, builds
   images, creates the database, runs migrations, seeds roles/admin, starts
   everything, waits until healthy):

   ```powershell
   .\scripts\first-run.ps1
   ```

   The first build downloads SQL Server (~1.5 GB) and Node images — expect
   several minutes. On WSL2/Linux: `bash scripts/first-run.sh`.

3. **Open the app**: http://localhost:3000

   - **Admin login**: the email in `.env` (`CC_ADMIN_EMAIL`, default
     `admin@example.com`); the generated password is in `.env`
     (`CC_ADMIN_INITIAL_PASSWORD`).
   - API health: http://localhost:8000/health
   - Create team members via **Admin → Users** (`POST /api/admin/users` from
     the admin account; the UI user manager arrives with the next phase).
   - Create an opportunity and upload an RFP to see the traceable flow.

4. **Verify the whole stack** (optional but recommended):

   ```powershell
   .\scripts\smoke.ps1     # health → login → opportunity → upload → honest 'pending parsing'
   ```

### What the first-run script does NOT do

- It never commits `.env` (git-ignored) and never sends secrets anywhere.
- It does not enable Ollama or any external LLM — the mock provider is the
  default (see "Enable the local LLM" below).
- It does not send emails (mock only).

### Manual alternative (same steps, by hand)

```powershell
Copy-Item .env.example .env        # then edit every placeholder value
docker compose up -d --build      # migrator runs automatically, then the API
docker compose logs -f migrator    # watch bootstrap + migrations + seed
```

---

## Daily run (start of each work session)

```powershell
.\scripts\dev-up.ps1      # WSL2/Linux: bash scripts/dev-up.sh
```

That is the entire daily routine: it starts the stack (or reuses running
containers), waits until `/health/ready` is green and prints the URLs. Data
persists in Docker volumes between runs — nothing is reset.

Daily commands you may also need:

| Task | Command |
|---|---|
| Stop the stack (data kept) | `docker compose stop` |
| Tail API logs | `docker compose logs -f api` |
| Tail background jobs | `docker compose logs -f api` (jobs run in the API container) |
| Run the smoke test | `.\scripts\smoke.ps1` |
| Health check | `curl http://localhost:8000/health/ready` |
| Reset EVERYTHING (deletes data) | `.\scripts\dev-reset.ps1` |
| Pull the latest code | `git pull` then `.\scripts\dev-up.ps1` |

If you changed backend or frontend code: `docker compose up -d --build`
(rebuild) — the daily command alone reuses the previously built images.

---

## Enable the local LLM (optional)

Default is the deterministic **mock** (no model needed, everything works and
is clearly labelled). To run local inference with Ollama:

1. Start the runtime (off by default to save RAM):
   `docker compose --profile llm up -d ollama`
2. Pull a small model sized to your hardware (16 GB laptop, CPU-first):
   `docker compose exec ollama ollama pull qwen2.5:0.5b`
3. In `.env`: set `OLLAMA_MODEL=qwen2.5:0.5b` and
   `LLM_DEFAULT_PROVIDER=ollama`, then `docker compose up -d api`.
4. Benchmark before relying on it — CPU inference is slow. Gemini (external)
   stays disabled without an API key and, even with one, only ever receives
   `public`/`synthetic` classified data (enforced before prompt construction).

---

## Repository layout

```
apps/
  web/                  Next.js 15 + TypeScript UI (login, opportunities, approvals)
  api/                  FastAPI application (routers, settings, bootstrap, seed)
services/               orchestrator (LangGraph + custom SQL checkpointer), llm_gateway,
                        storage, jobs, auth, audit, notifications (mock), document_ingestion (Phase 2 seam)
domain/                 SQLAlchemy entities per blueprint schema (core, sales, knowledge, agents, approvals, audit)
infrastructure/
  docker/               api.Dockerfile, web.Dockerfile
  sql/alembic/          migrations (schema-aware for SQL Server)
  qdrant/               collection initialisation
config/                 app.yaml, models.yaml (non-secret; ${ENV} references)
scripts/                first-run / dev-up / dev-reset / smoke (PowerShell + bash)
tests/                  unit + integration (SQLite locally; SQL Server in CI)
docs/                   decision register, ADRs, runbook, architecture overview
docker-compose.yml      the local-first stack
```

## Development

```powershell
pip install -r requirements-dev.txt
ruff check .                        # lint
python -m pytest tests/             # full suite (SQLite-backed)
alembic upgrade head                # only if you point DATABASE_URL at SQL Server
cd apps/web && npm ci && npm run build   # frontend type-check + build
```

CI (`.github/workflows/ci.yml`) runs ruff, the whole test suite on SQLite AND
against a real SQL Server 2022 container (proving the migrations), plus the
frontend build.

## Documentation

- `docs/decision-register.md` — OPEN decisions with owner/impact (blueprint rule:
  no silent assumptions)
- `docs/architecture/decisions.md` — ADR-0001…0005 (local-first, SQL Server +
  Qdrant, custom LangGraph checkpointer, in-process jobs, session auth)
- `docs/architecture/overview.md` — Phase 0/1 scope and request flow
- `docs/runbooks/local-dev.md` — troubleshooting, WSL2 memory tuning, backup/restore
- `docs/mocked-vs-live.md` — integration status detail

## Security notes (Phase 1 boundaries)

- The SA password is used only by the one-shot bootstrap; the API runtime uses
  the `carecatalyst_app` login (data read/write, no DDL), migrations use
  `carecatalyst_migrate`. The API container never receives the SA credential.
- Sessions: HttpOnly cookie, SHA-256 token hash stored server-side, explicit
  logout/revocation; deactivating a user revokes their sessions.
- Uploads: extension whitelist, magic-byte signature checks, 50 MB cap,
  immutable storage, content-hash duplicate detection. A malware-scanner seam
  exists (disabled pending an approved scanner).
- Approvals fail closed: no policy for an action → request refused. Approvals
  bind to the exact artefact version; edits invalidate them. Requesters can
  never approve their own request.
- Everything above lands in the append-only audit trail with correlation IDs.

## Status

Phase 0 + Phase 1 complete per blueprint v1.1 exit criteria. Next: Phase 2
(document intelligence: parsing, OCR fallback, chunking, embeddings,
ACL-aware retrieval and citations).
