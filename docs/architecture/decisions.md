# Architecture Decision Records — Phase 0+1

Each record follows the blueprint's ADR format: context, decision,
alternatives, consequences. Owner: the Bilpes/CareCatalyst maintainers.

---

## ADR-0001 — Local Docker-first development

**Status**: Confirmed (blueprint v1.1) · **Date**: 2026-12-07

**Context**: The product must run on a 16 GB laptop with Docker Desktop
(WSL2) before any cloud spend, and cloud/provider decisions are OPEN (D-01).

**Decision**: The entire stack (SQL Server, Qdrant, API, frontend, optional
Ollama) runs via docker-compose locally. Infrastructure is reached only
through adapters; nothing is hard-wired to a cloud provider. Ollama and
MailHog sit behind compose profiles so the default stack fits the memory
budget.

**Alternatives**: cloud-first (rejected: decisions OPEN + cost); bare-metal
installs (rejected: poor repeatability on Windows).

**Consequences**: first `up` is slow (image pulls); day-to-day is one
command. Cloud migration later only changes adapter configuration.

---

## ADR-0002 — SQL Server as system of record + Qdrant as retrieval index

**Status**: Confirmed (blueprint v1.1) · **Date**: 2026-12-07

**Context**: The original blueprint proposed PostgreSQL + pgvector; the
owner confirmed SQL Server (PREFERRED/CONFIRMED) and Qdrant
(PROPOSED DEFAULT) in v1.1. LangGraph ships no official SQL Server
checkpointer.

**Decision**: All structured business data and workflow state live in SQL
Server, split across the twelve blueprint schemas (core, sales,
requirements, architecture, talent, learning, delivery, demo, agents,
approvals, knowledge, audit). Qdrant stores only rebuildable vectors; every
vector record must resolve to a SQL Server document/version. UUIDs are
stored as canonical strings in `String(36)` columns for portability across
dialects and JSON APIs; optimistic concurrency uses an integer
`version_id` (rowversion is not portable to the SQLite test path).

**Alternatives**: PostgreSQL + pgvector (rejected by owner decision);
keeping vectors in SQL Server (rejected: Qdrant chosen for retrieval
quality/ops); native rowversion (rejected: test portability).

**Consequences**: migrations are SQL Server-dialect-aware; CI proves them
against a real SQL Server container; the same models also run on SQLite
(flattened schemas) for fast local tests.

---

## ADR-0003 — Custom LangGraph checkpointer on SQLAlchemy

**Status**: Confirmed (build Q&A) · **Date**: 2026-12-07

**Context**: LangGraph is the confirmed orchestrator, but there is no
official SQL Server checkpoint saver, and the blueprint requires workflow
state in the system of record with durable resume.

**Decision**: Implement `SqlAlchemyCheckpointSaver`
(`services/orchestrator/checkpointer.py`) against the `langgraph-checkpoint`
`BaseCheckpointSaver` protocol, persisting to `agents.checkpoints` /
`agents.checkpoint_writes`. `WorkflowRun`/`AgentEvent` remain the
business-facing source of truth; the checkpoint tables are raw graph state.
Unit tests prove save/load/resume roundtrips.

**Alternatives**: side database (Postgres/SQLite) with the official saver
(rejected: violates "SQL Server is the system of record"); journal-only
event log without durable resume (rejected: loses mid-workflow resume).

**Consequences**: the checkpointer must be kept compatible when
langgraph-checkpoint is upgraded (pinned in requirements.txt; upgrade with
regression evaluation per blueprint).

---

## ADR-0004 — In-process background job worker for Phase 0/1

**Status**: Confirmed (build Q&A) · **Date**: 2026-12-07

**Context**: Phase 1's only background work is document ingestion
(checksum verify + status transition). The blueprint v1.1 compose table
lists a worker as "optional V1". Memory budget is tight on the dev laptop.

**Decision**: Jobs live in the `knowledge.ingestion_jobs` table and are
executed by a background thread inside the API container with claim,
retry-with-backoff and max-attempts poison handling. Split into a dedicated
worker container at Phase 2 when long-running parsing/embeddings arrive.

**Alternatives**: dedicated worker container from day one (rejected: another
container on a 16 GB machine for near-zero work); Redis/Celery queue
(rejected: extra service, no requirement yet).

**Consequences**: the API container restart clears in-flight "running"
jobs only on container stop; the table design already supports claiming, so
the Phase 2 split is mechanical.

---

## ADR-0005 — Local session authentication behind an adapter boundary

**Status**: Confirmed (build Q&A) · **Date**: 2026-12-07

**Context**: Production SSO/OIDC is OPEN (D-02). The prototype still needs
real authentication, sessions and RBAC enforced server-side.

**Decision**: Email + password (bcrypt) with server-side sessions: the
HttpOnly cookie carries an opaque token; only its SHA-256 hash is stored.
Roles, permissions and their mapping are seeded per the blueprint personas;
permission checks are a FastAPI dependency that also audits denials. Auth
calls are centralised in `services/auth/` so the future OIDC adapter
replaces one module without touching routers.

**Alternatives**: JWT (rejected for V1: revocation semantics complicate the
approval gates); deferring auth (rejected: blueprint section 16 orders the
auth boundary before any sensitive data).

**Consequences**: rotating the session secret invalidates all sessions
(acceptable locally); the SSO migration later swaps the login/resolve
implementation, not the permission model.
