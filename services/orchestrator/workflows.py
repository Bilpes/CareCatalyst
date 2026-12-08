"""Phase 1 orchestrator workflows and event recording.

The ingestion workflow is intentionally small but REAL: it runs as a LangGraph
graph, persists durable checkpoints in SQL Server via the custom checkpointer,
and records AgentEvents for the audit trail. The final node sets the honest
status "pending_parsing" — actual parsing/OCR/chunking/embeddings arrive in
Phase 2 (Document intelligence), per the confirmed Phase 1 scope.
"""

from __future__ import annotations

import json
import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import sessionmaker

from domain.agents.models import AgentEvent, WorkflowRun, WorkflowStatus
from domain.db import DEFAULT_TENANT_ID, utcnow
from domain.knowledge.models import ExtractionStatus, SourceDocument
from services.orchestrator.checkpointer import SqlAlchemyCheckpointSaver
from services.storage import files as storage


class IngestionState(TypedDict, total=False):
    workflow_run_id: str
    document_id: str
    opportunity_id: str
    integrity: str
    extraction_status: str
    note: str


def record_agent_event(
    db, *, workflow_run_id: str, event_type: str, agent: str = "document_ingestion",
    status: str | None = None, payload: dict | None = None,
) -> None:
    db.add(
        AgentEvent(
            workflow_run_id=workflow_run_id,
            event_type=event_type,
            agent=agent,
            status=status,
            payload_json=json.dumps(payload or {}, ensure_ascii=False),
            occurred_at=utcnow(),
        )
    )


def create_ingestion_workflow(session_factory: sessionmaker, storage_root: str,
                              checkpointer: SqlAlchemyCheckpointSaver):
    """Build the Phase 1 document-ingestion graph.

    Nodes: START -> verify_integrity -> defer_parsing_to_phase_2 -> END
    """

    def verify_integrity(state: IngestionState) -> IngestionState:
        with session_factory() as db:
            run = db.get(WorkflowRun, state["workflow_run_id"])
            doc = db.get(SourceDocument, state["document_id"])
            if doc is None:
                raise RuntimeError(f"document {state['document_id']} not found")
            ok = storage.verify_checksum(storage_root, doc.storage_key, doc.content_hash)
            record_agent_event(
                db,
                workflow_run_id=run.id,
                event_type="integrity.verified" if ok else "integrity.failed",
                status="ok" if ok else "failed",
                payload={"content_hash": doc.content_hash},
            )
            db.commit()
            if not ok:
                raise RuntimeError(
                    "stored file checksum does not match the recorded hash"
                )
        return {"integrity": "verified"}

    def defer_parsing_to_phase_2(state: IngestionState) -> IngestionState:
        with session_factory() as db:
            run = db.get(WorkflowRun, state["workflow_run_id"])
            doc = db.get(SourceDocument, state["document_id"])
            doc.extraction_status = ExtractionStatus.PENDING_PARSING
            record_agent_event(
                db,
                workflow_run_id=run.id,
                event_type="extraction.deferred",
                status="pending_parsing",
                payload={
                    "reason": "document parsing is implemented in Phase 2 "
                              "(document intelligence)",
                },
            )
            db.commit()
        return {
            "extraction_status": ExtractionStatus.PENDING_PARSING,
            "note": "parsing arrives in Phase 2 (document intelligence)",
        }

    graph = StateGraph(IngestionState)
    graph.add_node("verify_integrity", verify_integrity)
    graph.add_node("defer_parsing_to_phase_2", defer_parsing_to_phase_2)
    graph.add_edge(START, "verify_integrity")
    graph.add_edge("verify_integrity", "defer_parsing_to_phase_2")
    graph.add_edge("defer_parsing_to_phase_2", END)
    return graph.compile(checkpointer=checkpointer)


def start_workflow_run(
    session_factory: sessionmaker, *, workflow_type: str, entity_type: str,
    entity_id: str, correlation_id: str | None = None,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> str:
    with session_factory() as db:
        run = WorkflowRun(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            workflow_type=workflow_type,
            entity_type=entity_type,
            entity_id=entity_id,
            status=WorkflowStatus.RUNNING,
            correlation_id=correlation_id,
            started_at=utcnow(),
        )
        db.add(run)
        db.commit()
        return run.id


def finish_workflow_run(session_factory: sessionmaker, run_id: str, *,
                        error: str | None = None) -> None:
    with session_factory() as db:
        run = db.get(WorkflowRun, run_id)
        if run is None:
            return
        run.status = (
            WorkflowStatus.FAILED if error else WorkflowStatus.COMPLETED
        )
        run.finished_at = utcnow()
        run.error = error
        db.commit()


__all__ = [
    "IngestionState",
    "create_ingestion_workflow",
    "finish_workflow_run",
    "record_agent_event",
    "start_workflow_run",
]
