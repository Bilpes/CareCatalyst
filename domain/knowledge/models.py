"""Knowledge/document catalogue entities (SQL schema: knowledge).

Phase 1 scope (confirmed): upload stores the original file immutably with
checksum and version, and the ingestion job reaches the honest status
"pending parsing". Actual parsing / OCR / chunking / embeddings arrive in
Phase 2 (Document intelligence) per blueprint v1.1 section 10.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UnicodeText, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from domain.db import Base, TimestampMixin, VersionMixin, fk, schema_for


class ExtractionStatus:
    UPLOADED = "uploaded"            # file stored, no job picked it up yet
    PENDING_PARSING = "pending_parsing"   # job ran; parsing arrives in Phase 2
    PARSING = "parsing"              # Phase 2
    PARSED = "parsed"                # Phase 2
    FAILED = "failed"


class SourceDocument(TimestampMixin, VersionMixin, Base):
    __tablename__ = "source_documents"
    __table_args__ = (
        UniqueConstraint("opportunity_id", "content_hash", name="uq_source_documents_opp_hash"),
        {"schema": schema_for("knowledge")},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    opportunity_id: Mapped[str] = mapped_column(
        String(36), ForeignKey(fk("sales.opportunities.id")), nullable=False, index=True
    )
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    # SHA-256 of the original bytes: integrity + duplicate detection.
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(128))
    file_extension: Mapped[str] = mapped_column(String(16), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    classification: Mapped[str] = mapped_column(String(32), nullable=False, default="internal")
    extraction_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ExtractionStatus.UPLOADED
    )
    extraction_error: Mapped[str | None] = mapped_column(UnicodeText)
    uploader_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey(fk("core.users.id")), nullable=True
    )


class JobStatus:
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobType:
    DOCUMENT_INGEST = "document.ingest"


class IngestionJob(TimestampMixin, Base):
    __tablename__ = "ingestion_jobs"
    __table_args__ = {"schema": schema_for("knowledge")}

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey(fk("knowledge.source_documents.id")), nullable=False, index=True
    )
    job_type: Mapped[str] = mapped_column(String(64), nullable=False, default="document.ingest")
    status: Mapped[str] = mapped_column(String(32), nullable=False,
                                    default=JobStatus.QUEUED, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    run_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False, index=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime())
    started_at: Mapped[datetime | None] = mapped_column(DateTime())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime())
    last_error: Mapped[str | None] = mapped_column(UnicodeText)
    result_json: Mapped[str | None] = mapped_column(UnicodeText)
