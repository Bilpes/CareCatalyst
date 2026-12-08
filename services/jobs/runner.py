"""In-process background job runner (confirmed Phase 0/1 decision, ADR-0004).

Jobs live in the ingestion_jobs table. The runner claims one due job at a
time, executes its handler and commits the outcome. Retries use fixed backoff
with a max-attempts poison limit. The worker runs as a background thread
inside the API container and is split into a dedicated container only when
long-running work justifies it (Phase 2+).
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from domain.db import utcnow
from domain.knowledge.models import IngestionJob, JobStatus, JobType
from services.orchestrator import workflows as orchestrator
from services.orchestrator.checkpointer import SqlAlchemyCheckpointSaver

logger = logging.getLogger("carecatalyst.jobs")


class RetryableJobError(Exception):
    """Handler failed; the job may be retried later."""


def run_document_ingest(job: IngestionJob, *, session_factory: sessionmaker,
                        storage_root: str, correlation_id: str | None = None) -> dict:
    """Execute the document-ingestion job through the LangGraph workflow."""
    with session_factory() as db:
        doc = db.get(domain_source_document(), job.source_document_id)
        if doc is None:
            raise RuntimeError(
                f"source document {job.source_document_id} not found"
            )
        opportunity_id = doc.opportunity_id

    checkpointer = SqlAlchemyCheckpointSaver(session_factory)
    graph = orchestrator.create_ingestion_workflow(
        session_factory, storage_root, checkpointer
    )
    run_id = orchestrator.start_workflow_run(
        session_factory,
        workflow_type="document.ingestion",
        entity_type="source_document",
        entity_id=job.source_document_id,
        correlation_id=correlation_id,
    )
    thread_id = f"ingest:{job.id}"
    try:
        graph.invoke(
            {
                "workflow_run_id": run_id,
                "document_id": job.source_document_id,
                "opportunity_id": opportunity_id,
            },
            config={"configurable": {"thread_id": thread_id}},
        )
    except Exception as exc:  # noqa: BLE001 - jobs must capture all failures
        orchestrator.finish_workflow_run(session_factory, run_id, error=str(exc))
        raise RetryableJobError(str(exc)) from exc
    orchestrator.finish_workflow_run(session_factory, run_id)
    return {
        "status": "deferred",
        "note": "document stored and verified; parsing arrives in Phase 2 "
                "(document intelligence)",
        "workflow_run_id": run_id,
        "thread_id": thread_id,
    }


def domain_source_document():
    from domain.knowledge.models import SourceDocument

    return SourceDocument


HANDLERS = {
    JobType.DOCUMENT_INGEST: run_document_ingest,
}


class JobRunner:
    def __init__(
        self,
        session_factory: sessionmaker,
        *,
        storage_root: str,
        backoff_seconds: int = 5,
    ) -> None:
        self._session_factory = session_factory
        self._storage_root = storage_root
        self._backoff = backoff_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------- one cycle
    def claim(self) -> IngestionJob | None:
        with self._session_factory() as db:
            job = db.scalar(
                select(IngestionJob)
                .where(IngestionJob.status == JobStatus.QUEUED,
                       IngestionJob.run_at <= utcnow())
                .order_by(IngestionJob.run_at)
                .limit(1)
            )
            if job is None:
                return None
            job.status = JobStatus.RUNNING
            job.claimed_at = utcnow()
            job.started_at = utcnow()
            job.attempts += 1
            db.commit()
            return job

    def run_once(self) -> bool:
        """Claim and execute at most one due job. Returns True if one ran."""
        job = self.claim()
        if job is None:
            return False
        handler = HANDLERS.get(job.job_type)
        job_id, doc_id, attempts = job.id, job.source_document_id, job.attempts
        correlation_id = job.id
        try:
            if handler is None:
                raise RetryableJobError(f"no handler for job type {job.job_type}")
            result = handler(
                job,
                session_factory=self._session_factory,
                storage_root=self._storage_root,
                correlation_id=correlation_id,
            )
        except Exception as exc:  # noqa: BLE001 - runner must never crash
            self._fail_or_requeue(job_id, attempts, str(exc))
            return True
        with self._session_factory() as db:
            row = db.get(IngestionJob, job_id)
            if row is not None:
                row.status = JobStatus.COMPLETED
                row.finished_at = utcnow()
                row.result_json = json.dumps(result, ensure_ascii=False)
                db.commit()
        logger.info("job completed type=%s document=%s", job.job_type, doc_id)
        return True

    def _fail_or_requeue(self, job_id: str, attempts: int, error: str) -> None:
        with self._session_factory() as db:
            row = db.get(IngestionJob, job_id)
            if row is None:
                return
            row.last_error = error[:4000]
            max_attempts = row.max_attempts
            if attempts >= max_attempts:
                row.status = JobStatus.FAILED
                row.finished_at = utcnow()
                logger.error(
                    "job failed permanently id=%s attempts=%s error=%s",
                    job_id, attempts, error,
                )
            else:
                row.status = JobStatus.QUEUED
                row.run_at = utcnow() + timedelta(seconds=self._backoff)
                logger.warning(
                    "job failed, requeued id=%s attempt=%s/%s error=%s",
                    job_id, attempts, max_attempts, error,
                )
            db.commit()

    # ------------------------------------------------------------ background
    def start_background(self, poll_interval_seconds: int = 2) -> None:
        def loop() -> None:
            logger.info("job worker started (interval=%ss)", poll_interval_seconds)
            while not self._stop.is_set():
                try:
                    self.run_once()
                except Exception:  # noqa: BLE001
                    logger.exception("job runner cycle crashed; continuing")
                self._stop.wait(poll_interval_seconds)
            logger.info("job worker stopped")

        self._thread = threading.Thread(
            target=loop, name="cc-job-worker", daemon=True
        )
        self._thread.start()

    def stop_background(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
