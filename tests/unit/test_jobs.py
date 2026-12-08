"""Unit/integration tests: background job runner and the ingestion workflow.

Verifies the honest Phase 1 behaviour: a queued document.ingest job is claimed
by the runner, the stored file's checksum is verified, the workflow runs as a
LangGraph graph with durable checkpoints, and the document lands in
"pending_parsing" with a completed job — never fake "parsed" states.
"""

from __future__ import annotations

import io

from conftest import run_jobs_once
from sqlalchemy import select

import domain.agents.models  # noqa: F401
import domain.core.models  # noqa: F401
import domain.knowledge.models  # noqa: F401
import domain.sales.models  # noqa: F401
from domain.agents.models import AgentEvent, WorkflowRun, WorkflowStatus
from domain.db import DEFAULT_TENANT_ID, utcnow
from domain.knowledge.models import (
    ExtractionStatus,
    IngestionJob,
    JobStatus,
    SourceDocument,
)
from domain.sales.models import Opportunity
from services.storage import files as storage


def seed_document_with_job(tmp_path, session_factory) -> tuple[str, str, str]:
    """Create an opportunity, a stored file, a SourceDocument and a queued job."""
    import uuid

    with session_factory() as db:
        opportunity = Opportunity(
            id=str(uuid.uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            title="Job runner test opportunity",
            stage="Draft",
        )
        db.add(opportunity)
        db.flush()

        content = b"SYNTHETIC / TEST DATA - RFP body for job runner tests"
        digest, _, _, tmp = storage.spool_upload(
            io.BytesIO(content), str(tmp_path)
        )
        document = SourceDocument(
            id=str(uuid.uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            opportunity_id=opportunity.id,
            original_filename="rfp.txt",
            storage_key=storage.storage_key(
                opportunity_id=opportunity.id,
                document_id=str(uuid.uuid4()),
                version=1,
                filename="rfp.txt",
            ),
            content_hash=digest,
            size_bytes=len(content),
            mime_type="text/plain",
            file_extension="txt",
            classification="synthetic",
            extraction_status=ExtractionStatus.UPLOADED,
        )
        # fix storage key to the real document id
        document.storage_key = storage.storage_key(
            opportunity_id=opportunity.id,
            document_id=document.id,
            version=1,
            filename="rfp.txt",
        )
        storage.commit_spooled(tmp, str(tmp_path), document.storage_key)
        db.add(document)
        db.flush()

        job = IngestionJob(
            id=str(uuid.uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            source_document_id=document.id,
            job_type="document.ingest",
            status=JobStatus.QUEUED,
            max_attempts=3,
            run_at=utcnow(),
        )
        db.add(job)
        db.commit()
        return job.id, document.id, document.storage_key


def test_job_runs_and_defers_parsing_honestly(app):
    job_id, document_id, storage_key = seed_document_with_job(
        app.state.storage_root, app.state.session_factory
    )

    run_jobs_once(app)

    with app.state.session_factory() as db:
        job = db.get(IngestionJob, job_id)
        document = db.get(SourceDocument, document_id)
        assert job.status == JobStatus.COMPLETED, job.last_error
        assert document.extraction_status == ExtractionStatus.PENDING_PARSING
        assert "Phase 2" in (job.result_json or "")

        runs = db.scalars(
            select(WorkflowRun).where(
                WorkflowRun.entity_id == document_id,
                WorkflowRun.status == WorkflowStatus.COMPLETED,
            )
        ).all()
        assert runs, "expected a completed workflow run for the document"

        events = db.scalars(
            select(AgentEvent)
            .where(AgentEvent.workflow_run_id == runs[0].id)
            .order_by(AgentEvent.id)
        ).all()
        types = [e.event_type for e in events]
        assert "integrity.verified" in types
        assert "extraction.deferred" in types


def test_job_retry_then_failure_on_missing_file(app):
    job_id, document_id, storage_key = seed_document_with_job(
        app.state.storage_root, app.state.session_factory
    )
    # Corrupt the stored file so integrity verification fails.
    from pathlib import Path

    Path(app.state.storage_root, storage_key).write_bytes(b"tampered")

    from services.jobs.runner import JobRunner

    runner = JobRunner(app.state.session_factory,
                       storage_root=app.state.storage_root, backoff_seconds=0)
    # attempts 1..3 all fail -> the job lands in FAILED, never silently lost
    for _ in range(3):
        runner.run_once()

    with app.state.session_factory() as db:
        job = db.get(IngestionJob, job_id)
        document = db.get(SourceDocument, document_id)
        assert job.status == JobStatus.FAILED
        assert job.attempts == 3
        assert job.last_error
        # document stays honest: not parsed, still uploaded state
        assert document.extraction_status == ExtractionStatus.UPLOADED


def test_job_backoff_requeues(app):
    job_id, document_id, storage_key = seed_document_with_job(
        app.state.storage_root, app.state.session_factory
    )
    from pathlib import Path

    Path(app.state.storage_root, storage_key).write_bytes(b"tampered")

    from services.jobs.runner import JobRunner

    runner = JobRunner(app.state.session_factory,
                       storage_root=app.state.storage_root, backoff_seconds=5)
    runner.run_once()

    with app.state.session_factory() as db:
        job = db.get(IngestionJob, job_id)
        assert job.status == JobStatus.QUEUED
        assert job.attempts == 1
        assert job.run_at > utcnow()  # scheduled with backoff
