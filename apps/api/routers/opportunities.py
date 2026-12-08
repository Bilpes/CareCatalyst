"""Opportunity endpoints: intake, list, detail, update, stage transitions and
the per-opportunity audit trail. Stage changes follow the deterministic state
machine in domain/sales/models.py; moving to Submitted additionally requires
an APPROVED approval request bound to the current opportunity version."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.correlation import get_correlation_id
from apps.api.deps import get_db, require_permission
from apps.api.errors import AppError, NotFound, ValidationAppError
from domain.approvals.models import ApprovalAction, ApprovalRequest, ApprovalStatus
from domain.audit.models import AuditEvent
from domain.core.models import User
from domain.db import DEFAULT_TENANT_ID
from domain.sales.models import (
    Account,
    InvalidTransition,
    MissingBlockedContext,
    Opportunity,
    OpportunityStage,
    allowed_transitions,
    validate_transition,
)
from services.audit.recorder import record

router = APIRouter(prefix="/api/opportunities", tags=["opportunities"])


class OpportunityCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str | None = None
    client_name: str | None = Field(default=None, min_length=1, max_length=255)
    deadline: date | None = None
    confidentiality: str = "internal"


class OpportunityUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = None
    deadline: date | None = None
    confidentiality: str | None = None
    owner_user_id: str | None = None


class TransitionRequest(BaseModel):
    to_stage: str
    reason: str | None = None
    owner: str | None = None
    next_action: str | None = None
    comments: str | None = None


class OpportunityOut(BaseModel):
    id: str
    title: str
    description: str | None
    client_name: str | None
    stage: str
    confidentiality: str
    owner_user_id: str | None
    deadline: date | None
    blocked_reason: str | None
    blocked_next_action: str | None
    version: int
    created_at: str
    updated_at: str


def _serialize(db: Session, opportunity: Opportunity) -> OpportunityOut:
    account = (
        db.get(Account, opportunity.account_id)
        if opportunity.account_id else None
    )
    return OpportunityOut(
        id=opportunity.id,
        title=opportunity.title,
        description=opportunity.description,
        client_name=account.name if account else None,
        stage=opportunity.stage,
        confidentiality=opportunity.confidentiality,
        owner_user_id=opportunity.owner_user_id,
        deadline=opportunity.deadline,
        blocked_reason=opportunity.blocked_reason,
        blocked_next_action=opportunity.blocked_next_action,
        version=opportunity.version_id,
        created_at=opportunity.created_at.isoformat() + "Z",
        updated_at=opportunity.updated_at.isoformat() + "Z",
    )


def _get_or_404(db: Session, opportunity_id: str) -> Opportunity:
    opportunity = db.get(Opportunity, opportunity_id)
    if opportunity is None:
        raise NotFound(f"Opportunity {opportunity_id} not found.")
    return opportunity


def _find_or_create_account(db: Session, *, client_name: str) -> Account:
    account = db.scalar(select(Account).where(Account.name == client_name))
    if account is None:
        account = Account(
            id=str(uuid.uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            name=client_name,
        )
        db.add(account)
        db.flush()
    return account


@router.get("", response_model=list[OpportunityOut])
def list_opportunities(stage: str | None = None,
                       user: User = Depends(require_permission("opportunity:read")),
                       db: Session = Depends(get_db)) -> list[OpportunityOut]:
    query = select(Opportunity).order_by(Opportunity.created_at.desc())
    if stage:
        query = query.where(Opportunity.stage == stage)
    return [_serialize(db, o) for o in db.scalars(query).all()]


@router.post("", response_model=OpportunityOut, status_code=201)
def create_opportunity(
    payload: OpportunityCreate,
    user: User = Depends(require_permission("opportunity:create")),
    db: Session = Depends(get_db),
) -> OpportunityOut:
    if payload.confidentiality not in {
        "public", "synthetic", "internal", "confidential", "restricted",
    }:
        raise ValidationAppError("Unknown confidentiality classification.")
    account = (
        _find_or_create_account(db, client_name=payload.client_name)
        if payload.client_name else None
    )
    opportunity = Opportunity(
        id=str(uuid.uuid4()),
        tenant_id=DEFAULT_TENANT_ID,
        account_id=account.id if account else None,
        title=payload.title,
        description=payload.description,
        stage=OpportunityStage.DRAFT.value,
        confidentiality=payload.confidentiality,
        owner_user_id=user.id,
        deadline=payload.deadline,
    )
    db.add(opportunity)
    db.flush()
    record(
        db,
        action="opportunity.created",
        actor_id=user.id,
        tenant_id=user.tenant_id,
        target_type="opportunity",
        target_id=opportunity.id,
        correlation_id=get_correlation_id(),
        details={"title": opportunity.title,
                 "confidentiality": opportunity.confidentiality},
    )
    return _serialize(db, opportunity)


@router.get("/{opportunity_id}")
def get_opportunity(
    opportunity_id: str,
    user: User = Depends(require_permission("opportunity:read")),
    db: Session = Depends(get_db),
) -> dict:
    opportunity = _get_or_404(db, opportunity_id)
    return {
        "opportunity": _serialize(db, opportunity).model_dump(),
        "allowed_transitions": allowed_transitions(opportunity.stage),
    }


@router.patch("/{opportunity_id}", response_model=OpportunityOut)
def update_opportunity(
    opportunity_id: str,
    payload: OpportunityUpdate,
    request: Request,
    user: User = Depends(require_permission("opportunity:update")),
    db: Session = Depends(get_db),
) -> OpportunityOut:
    opportunity = _get_or_404(db, opportunity_id)
    if payload.confidentiality and payload.confidentiality not in {
        "public", "synthetic", "internal", "confidential", "restricted",
    }:
        raise ValidationAppError("Unknown confidentiality classification.")
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    for field, value in changes.items():
        setattr(opportunity, field, value)
    db.flush()
    # Approval binding rule: any edit invalidates pending approvals for this
    # artefact version; they must be re-requested against the new version.
    pending = db.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.artefact_type == "opportunity",
            ApprovalRequest.artefact_id == opportunity.id,
            ApprovalRequest.status == ApprovalStatus.PENDING,
        )
    ).all()
    for approval in pending:
        approval.status = ApprovalStatus.CANCELLED
        record(
            db,
            action="approval.cancelled_stale",
            actor_id=user.id,
            target_type="approval_request",
            target_id=approval.id,
            correlation_id=get_correlation_id(),
            details={"reason": "artefact modified after request"},
        )
    record(
        db,
        action="opportunity.updated",
        actor_id=user.id,
        tenant_id=user.tenant_id,
        target_type="opportunity",
        target_id=opportunity.id,
        correlation_id=get_correlation_id(),
        details={"fields": sorted(changes.keys())},
    )
    return _serialize(db, opportunity)


@router.post("/{opportunity_id}/transitions", response_model=OpportunityOut)
def transition_opportunity(
    opportunity_id: str,
    payload: TransitionRequest,
    user: User = Depends(require_permission("opportunity:transition")),
    db: Session = Depends(get_db),
) -> OpportunityOut:
    opportunity = _get_or_404(db, opportunity_id)
    try:
        validate_transition(
            opportunity.stage,
            payload.to_stage,
            blocked_context={
                "reason": payload.reason,
                "owner": payload.owner,
                "next_action": payload.next_action,
            },
        )
    except InvalidTransition as exc:
        raise ValidationAppError(str(exc)) from exc
    except MissingBlockedContext as exc:
        raise ValidationAppError(str(exc)) from exc

    if payload.to_stage == OpportunityStage.SUBMITTED.value:
        approved = db.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.action_key == ApprovalAction.OPPORTUNITY_SUBMIT,
                ApprovalRequest.artefact_type == "opportunity",
                ApprovalRequest.artefact_id == opportunity.id,
                ApprovalRequest.artefact_version == opportunity.version_id,
                ApprovalRequest.status == ApprovalStatus.APPROVED,
            )
        )
        if approved is None:
            raise AppError(
                "Submission requires an approved 'opportunity.submit' approval "
                "request bound to the current version of this opportunity.",
                details={"required_action_key": ApprovalAction.OPPORTUNITY_SUBMIT,
                         "current_version": opportunity.version_id},
            )

    previous = opportunity.stage
    opportunity.stage = payload.to_stage
    if payload.to_stage == OpportunityStage.BLOCKED.value:
        opportunity.blocked_reason = payload.reason
        opportunity.blocked_owner_user_id = payload.owner
        opportunity.blocked_next_action = payload.next_action
    elif previous == OpportunityStage.BLOCKED.value:
        opportunity.blocked_reason = None
        opportunity.blocked_owner_user_id = None
        opportunity.blocked_next_action = None
    db.flush()
    record(
        db,
        action="opportunity.stage_changed",
        actor_id=user.id,
        tenant_id=user.tenant_id,
        target_type="opportunity",
        target_id=opportunity.id,
        correlation_id=get_correlation_id(),
        details={
            "from": previous,
            "to": payload.to_stage,
            "comments": payload.comments,
        },
    )
    return _serialize(db, opportunity)


@router.get("/{opportunity_id}/audit")
def opportunity_audit(
    opportunity_id: str,
    user: User = Depends(require_permission("audit:read")),
    db: Session = Depends(get_db),
    request: Request = None,
) -> list[dict]:
    _get_or_404(db, opportunity_id)  # ensure it exists
    events = db.scalars(
        select(AuditEvent)
        .where(
            (AuditEvent.target_type == "opportunity")
            | ((AuditEvent.target_type == "source_document")
               & (AuditEvent.details_json.like(f"%{opportunity_id}%")))
        )
        .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        .limit(200)
    ).all()
    return [
        {
            "id": event.id,
            "occurred_at": event.occurred_at.isoformat() + "Z",
            "actor_type": event.actor_type,
            "actor_id": event.actor_id,
            "action": event.action,
            "target_type": event.target_type,
            "target_id": event.target_id,
            "outcome": event.outcome,
            "correlation_id": event.correlation_id,
            "details": event.details_json,
        }
        for event in events
    ]
