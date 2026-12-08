# Architecture overview — Phase 0+1

## Scope

Phase 0 (local foundation) + Phase 1 (core platform) of the CareCatalyst
blueprint v1.1. Exit criteria met:

- One documented local startup path (`scripts/first-run.*`, `scripts/dev-up.*`);
  migrations run; health checks pass; secrets excluded from Git.
- A user can log in, create an opportunity, upload a sample RFP and see its
  processing state (`pending parsing`, honestly, until Phase 2).

## Logical flow

```
Next.js UI (localhost:3000)
   │  fetch, credentials: include, CORS-scoped
   ▼
FastAPI (localhost:8000)  ── CorrelationMiddleware (X-Correlation-ID)
   │  auth dependency → session → RBAC permission check (audited)
   ├── domain services (SQLAlchemy) ──► SQL Server (12 schemas)
   ├── storage service (immutable writes) ──► documents volume
   ├── job runner (in-process, claim/retry/backoff)
   │       └── LangGraph ingestion workflow
   │             └── custom SQLAlchemy checkpointer ──► agents.checkpoints
   ├── approval framework (fail-closed, version-bound) ──► approvals schema
   ├── audit recorder (append-only, redacted) ──► audit schema
   └── LLM gateway (mock default / Ollama / Gemini-policy)
```

The UI never touches SQL Server, Qdrant or Ollama directly — everything goes
through authenticated backend APIs (blueprint v1.1 core rule).

## Module map

| Path | Responsibility |
|---|---|
| `apps/api` | FastAPI app factory, settings, routers (health, auth, opportunities, documents, approvals, admin), seed, container bootstrap |
| `apps/web` | Next.js 15 App Router UI: login, opportunity dashboard/detail, approvals |
| `services/auth` | bcrypt hashing, server-side sessions, effective permissions |
| `services/audit` | Append-only audit events with redaction |
| `services/storage` | Upload validation (extension/magic/size), spool → immutable commit, checksums |
| `services/jobs` | Claim/retry/backoff runner + handlers (in-process; ADR-0004) |
| `services/orchestrator` | Custom LangGraph checkpointer (ADR-0003), ingestion workflow, WorkflowRun/AgentEvent recording |
| `services/llm_gateway` | Provider-neutral contract, mock/Ollama/Gemini adapters, fail-closed classification routing |
| `services/notifications` | Mock email sink (external delivery gated on approvals) |
| `services/document_ingestion` | Phase 2 seam (parser registry intentionally empty) |
| `domain/*` | SQLAlchemy entities per blueprint schema + the opportunity state machine |
| `infrastructure/sql` | Alembic migrations (SQL Server, schema-aware) |
| `config` | `app.yaml` + `models.yaml` (non-secret; `${ENV}` references) |

## Key deterministic rules (never delegated to an LLM)

- Opportunity stage transitions: `domain/sales/state_machine.py` — including
  the Blocked state that requires reason, owner and next action.
- Submit gate: an opportunity may only reach `Submitted` with an approved
  `opportunity.submit` request bound to its **current** version; any edit
  cancels pending approvals.
- Approval fail-closed: no active policy for an action key → request refused.
- LLM routing: unknown classification → refuse; external provider with
  non-allowed classification → refuse before prompt construction; fallback
  never moves confidential data to an external provider.

## Testing strategy

- `tests/unit` — state machine, storage validation, gateway policy, mock
  determinism, checkpointer roundtrips, job runner semantics.
- `tests/integration` — full API flows via `TestClient` (auth, RBAC denials
  audited, opportunity lifecycle, upload/duplicate/download, approvals).
- Same tests run on SQLite (flattened schemas, per-test databases) and, in CI,
  against a real SQL Server 2022 container whose schema was created by the
  migration — proving migration/model parity on the production dialect.
- `tests/rag`, `tests/e2e`, `tests/evals` are Phase 2+ placeholders
  (retrieval quality, browser flows, golden evaluation sets).
