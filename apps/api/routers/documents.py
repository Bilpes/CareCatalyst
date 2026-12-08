"""Document endpoints: upload (immutable storage + checksum + duplicate
detection + ingestion job), list, detail, download and job status. Phase 1
uploads end in the honest status "pending parsing"; parsing is Phase 2."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.correlation import get_correlation_id
from apps.api.deps import get_db, require_permission
from apps.api.errors import AppError, NotFound, ValidationAppError
from domain.core.models import User
from domain.db import DEFAULT_TENANT_ID
from domain.knowledge.models import (
    IngestionJob,
    JobStatus,
    JobType,
    SourceDocument,
)
from domain.sales.models import Opportunity
from services.audit.recorder import record
from services.storage import files as storage

router = APIRouter(prefix="/api", tags=["documents"])

CLASSIFICATIONS = {"public", "synthetic", "internal", "confidential", "restricted"}


class DocumentOut(BaseModel):
    id: str
    opportunity_id: str
    original_filename: str
    content_hash: str
    size_bytes: int
    mime_type: str | None
    file_extension: str
    classification: str
    extraction_status: str
    version: int
    created_at: str


def _serialize(document: SourceDocument) -> DocumentOut:
    return DocumentOut(
        id=document.id,
        opportunity_id=document.opportunity_id,
        original_filename=document.original_filename,
        content_hash=document.content_hash,
        size_bytes=document.size_bytes,
        mime_type=document.mime_type,
        file_extension=document.file_extension,
        classification=document.classification,
        extraction_status=document.extraction_status,
        version=document.version_id,
        created_at=document.created_at.isoformat() + "Z",
    )


def _get_opportunity_or_404(db: Session, opportunity_id: str) -> Opportunity:
    opportunity = db.get(Opportunity, opportunity_id)
    if opportunity is None:
        raise NotFound(f"Opportunity {opportunity_id} not found.")
    return opportunity


@router.post("/opportunities/{opportunity_id}/documents", status_code=201)
def upload_document(
    opportunity_id: str,
    request: Request,
    file: UploadFile = File(...),
    classification: str | None = Form(default=None),
    user: User = Depends(require_permission("document:upload")),
    db: Session = Depends(get_db),
) -> dict:
    app = request.app
    upload_config = app.state.upload_config()
    opportunity = _get_opportunity_or_404(db, opportunity_id)
    effective_classification = classification or opportunity.confidentiality
    if effective_classification not in CLASSIFICATIONS:
        raise ValidationAppError("Unknown classification.")

    filename = storage.safe_filename(file.filename or "upload")
    tmp_root = str(app.state.storage_root).rstrip("/") + "/.tmp"

    tmp_path: str | None = None
    try:
        try:
            content_hash, size, first_bytes, tmp_path = storage.spool_upload(
                file.file, tmp_root
            )
            storage.validate_upload(
                filename=filename,
                size=size,
                allowed_extensions=upload_config["allowed_extensions"],
                max_size_mb=upload_config["max_size_mb"],
                first_bytes=first_bytes,
            )
        except storage.FileValidationError as exc:
            raise ValidationAppError(str(exc)) from exc

        duplicate = db.scalar(
            select(SourceDocument).where(
                SourceDocument.opportunity_id == opportunity.id,
                SourceDocument.content_hash == content_hash,
            )
        )
        if duplicate is not None:
            record(
                db,
                action="document.duplicate_detected",
                actor_id=user.id,
                tenant_id=user.tenant_id,
                target_type="source_document",
                target_id=duplicate.id,
                correlation_id=get_correlation_id(),
                details={"content_hash": content_hash,
                         "existing_document_id": duplicate.id},
            )
            return {
                "document": _serialize(duplicate).model_dump(),
                "duplicate_detected": True,
                "job_id": None,
                "note": "identical content already stored for this "
                        "opportunity (content-hash duplicate detection)",
            }

        document = SourceDocument(
            id=str(uuid.uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            opportunity_id=opportunity.id,
            original_filename=filename,
            storage_key="",
            content_hash=content_hash,
            size_bytes=size,
            mime_type=file.content_type,
            file_extension=filename.rsplit(".", 1)[-1].lower(),
            classification=effective_classification,
            extraction_status="uploaded",
            uploader_user_id=user.id,
        )
        document.storage_key = storage.storage_key(
            opportunity_id=opportunity.id,
            document_id=document.id,
            version=1,
            filename=filename,
        )
        try:
            storage.commit_spooled(tmp_path, app.state.storage_root,
                                    document.storage_key)
        except storage.FileValidationError as exc:
            raise AppError(str(exc)) from exc
        tmp_path = None  # committed; ownership transferred


        db.add(document)
        db.flush()
        job = IngestionJob(
            id=str(uuid.uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            source_document_id=document.id,
            job_type=JobType.DOCUMENT_INGEST,
            status=JobStatus.QUEUED,
            max_attempts=3,
            run_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db.add(job)
        db.flush()
        record(
            db,
            action="document.uploaded",
            actor_id=user.id,
            tenant_id=user.tenant_id,
            target_type="source_document",
            target_id=document.id,
            correlation_id=get_correlation_id(),
            details={
                "filename": filename,
                "size_bytes": size,
                "content_hash": content_hash,
                "classification": effective_classification,
                "opportunity_id": opportunity.id,
                "job_id": job.id,
            },
        )
        return {
            "document": _serialize(document).model_dump(),
            "duplicate_detected": False,
            "job_id": job.id,
            "note": "stored immutably; queued for ingestion "
                    "(parsing lands in Phase 2)",
        }
    finally:
        storage.discard_spooled(tmp_path)


@router.get("/opportunities/{opportunity_id}/documents",
            response_model=list[DocumentOut])
def list_documents(
    opportunity_id: str,
    user: User = Depends(require_permission("document:read")),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    _get_opportunity_or_404(db, opportunity_id)
    documents = db.scalars(
        select(SourceDocument)
        .where(SourceDocument.opportunity_id == opportunity_id)
        .order_by(SourceDocument.created_at.desc())
    ).all()
    return [_serialize(d) for d in documents]


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: str,
    user: User = Depends(require_permission("document:read")),
    db: Session = Depends(get_db),
) -> DocumentOut:
    document = db.get(SourceDocument, document_id)
    if document is None:
        raise NotFound(f"Document {document_id} not found.")
    return _serialize(document)


@router.get("/documents/{document_id}/download")
def download_document(
    document_id: str,
    request: Request,
    user: User = Depends(require_permission("document:read")),
    db: Session = Depends(get_db),
) -> FileResponse:
    document = db.get(SourceDocument, document_id)
    if document is None:
        raise NotFound(f"Document {document_id} not found.")
    record(
        db,
        action="document.downloaded",
        actor_id=user.id,
        tenant_id=user.tenant_id,
        target_type="source_document",
        target_id=document.id,
        correlation_id=get_correlation_id(),
    )
    path = storage.open_document(request.app.state.storage_root,
                                  document.storage_key)
    return FileResponse(path, filename=document.original_filename)


@router.get("/jobs/{job_id}")
def get_job(
    job_id: str,
    user: User = Depends(require_permission("document:read")),
    db: Session = Depends(get_db),
) -> dict:
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise NotFound(f"Job {job_id} not found.")
    return {
        "id": job.id,
        "source_document_id": job.source_document_id,
        "job_type": job.job_type,
        "status": job.status,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "last_error": job.last_error,
        "result": json.loads(job.result_json) if job.result_json else None,
    }
