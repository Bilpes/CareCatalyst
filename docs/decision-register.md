# Decision register — CareCatalyst Phase 0+1

Rule (blueprint v1.1, "Build rules — no assumptions"): every unresolved
decision is recorded with status, owner, date and impact. A decision marked
OPEN is deliberately NOT guessed by the code; the implementation fails
closed or stays mock until it is resolved.

## Confirmed decisions (implemented)

| ID | Decision | Date | Where implemented |
|---|---|---|---|
| C-01 | Local Docker-first development; cloud deferred | 2026-12-07 | `docker-compose.yml`, ADR-0001 |
| C-02 | SQL Server = system of record; Qdrant = retrieval index | 2026-12-07 | `infrastructure/sql/alembic/versions/0001_initial_phase01.py`, ADR-0002 |
| C-03 | SQL Server **Developer** edition for local development | 2026-12-07 | `docker-compose.yml` (`MSSQL_PID: Developer`) |
| C-04 | Local persistent volume for original files; object storage adapter later | 2026-12-07 | `services/storage/files.py`, compose volumes |
| C-05 | Ollama = preferred local model runtime; deterministic mock = REQUIRED default for dev/CI | 2026-12-07 | `config/models.yaml`, `services/llm_gateway/*` |
| C-06 | Gemini optional, `public`/`synthetic` data only, disabled without a key | 2026-12-07 | `services/llm_gateway/router.py` (policy checked before prompt construction) |
| C-07 | Phase 1 upload semantics = status-only (`pending parsing`); parsing is Phase 2 | 2026-12-07 | `services/orchestrator/workflows.py` |
| C-08 | Windows + Docker Desktop (WSL2) dev machine | 2026-12-07 | `scripts/*.ps1` + WSL2 notes in runbook |
| C-09 | Single tenant with `tenant_id` reserved; multi-tenant isolation tests later | 2026-12-07 | `domain/db.py` (`DEFAULT_TENANT_ID`) |
| C-10 | Custom LangGraph checkpointer on SQLAlchemy → SQL Server | 2026-12-07 | `services/orchestrator/checkpointer.py`, ADR-0003 |
| C-11 | In-process job worker; split to a worker container at Phase 2 | 2026-12-07 | `services/jobs/runner.py`, ADR-0004 |
| C-12 | English UI (hard-coded); English voice confirmed in blueprint | 2026-12-07 | `apps/web` |
| C-13 | Email = mock sink only in V1 | 2026-12-07 | `services/notifications/__init__.py` |

## OPEN decisions (not assumed; failing closed or mock until resolved)

| ID | Decision needed | Owner | Date opened | Impact while OPEN |
|---|---|---|---|---|
| D-01 | Cloud provider, region, data residency | product owner | 2026-12-07 | Deployment stays local; infrastructure kept portable |
| D-02 | Identity provider / production SSO | platform owner | 2026-12-07 | Prototype uses local auth behind an adapter boundary (ADR-0005) |
| D-03 | Approved LLM providers/models beyond local Ollama | AI platform owner | 2026-12-07 | Gemini stays disabled; no external model traffic |
| D-04 | Source systems for case studies, skills, project history | knowledge owner | 2026-12-07 | Knowledge base starts empty; no fabricated company records |
| D-05 | Git host CI platform policy (GitHub Actions assumed for now) | engineering lead | 2026-12-07 | CI workflow file provided; no other runner configured |
| D-06 | Approval authority matrix beyond `opportunity.submit` (who approves estimates, learning plans, proposals) | leadership | 2026-12-07 | Only the submit gate is active; all other gated actions fail closed |
| D-07 | Data/audit retention policy | compliance owner | 2026-12-07 | Audit retention = unlimited locally (`audit.retention_days: null`) |
| D-08 | Commercial model visibility (presales effort, demo cost, margin) | finance | 2026-12-07 | No commercial fields displayed or computed |
| D-09 | Pilot use case confirmation (proposed: AI-assisted QA automation) | product owner | 2026-12-07 | Phase 3 agent workflows will need this before tuning |
| D-10 | Sample RFP approved for use | product owner | 2026-12-07 | Tests use labelled SYNTHETIC fixtures only |
| D-11 | Email platform (Microsoft 365 vs Google Workspace) + IT approval | IT owner | 2026-12-07 | External sending disabled; mock sink only |
| D-12 | STT/TTS provider for voice (post-V1) | product owner | 2026-12-07 | Voice disabled in V1 |
| D-13 | Upgraded hardware (CPU/RAM/GPU/VRAM) for local inference | owner | 2026-12-07 | `OLLAMA_MODEL` left as a placeholder; mock default |
| D-14 | SQL Server licence entitlement for any hosted deployment | procurement | 2026-12-07 | Developer edition = dev/test only; production blocked |

## Change log

- 2026-12-07 — Phase 0+1 baseline; C-01…C-13 confirmed in the build Q&A;
  D-01…D-14 carried over from blueprint v1.1 decision registers.
