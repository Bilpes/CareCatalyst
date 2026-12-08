# Observability note (Phase 0+1)

Per blueprint v1.1 ("structured logs first; OpenTelemetry-compatible
instrumentation later"), Phase 0+1 ships:

- Structured JSON logs on stdout and to the rotating `app.log` volume
  (`apps/api/logging_setup.py`).
- A correlation ID per request, propagated into logs, audit events and
  response headers (`apps/api/correlation.py`), so one opportunity/workflow
  is traceable across API, workflow and job calls.
- Agent/workflow events in SQL Server (`agents.workflow_runs`,
  `agents.agent_events`) with status, timestamps and payloads — the
  foundation for the Phase 6 activity timeline and spoken narration.
- LLM gateway results carry provider, model, latency and usage metadata;
  provider routing decisions and fallbacks are recorded in result notes.

OpenTelemetry-compatible export (traces + metrics) is intentionally deferred
until an observability backend is chosen; the JSON log shape is designed to
be forwarded without reformatting.
