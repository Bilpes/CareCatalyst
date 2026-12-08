"""Approval endpoints: list, request, decide.

Fail-closed rule (blueprint v1.1, D-06): when no active policy exists for an
action key the request is refused — the system never presumes an approver.
Decisions bind to the exact artefact version; a stale request must be
re-requested after the artefact changes.
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.correlation import get_correlation_id
from apps.api.deps import get_db, require_permission
from apps.api.errors import Conflict, NotFound, PermissionDenied, ValidationAppError
from domain.approvals.models import (
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalStatus,
)
from domain.audit.models import Outcome
from domain.core.models import User
from domain.db import DEFAULT_TENANT_ID
from services.audit.recorder import record

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


class ApprovalRequestIn(BaseModel):
    action_key: str = Field(min_length=3, max_length=64)
    artefact_type: str = Field(min_length=3, max_length=64)
    artefact_id: str = Field(min_length=10)
    artefact_version: int | None = Field(default=None, ge=1)


class DecideRequest(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    comments: str | None = None


class ApprovalOut(BaseModel):
    id: str
    action_key: str
    artefact_type: str
    artefact_id: str
    artefact_version: int
    requested_by: str
    status: str
    decided_by: str | None
    decision: str | None
    comments: str | None
    decided_at: str | None
    created_at: str


def _serialize(row: ApprovalRequest) -> ApprovalOut:
    return ApprovalOut(
        id=row.id,
        action_key=row.action_key,
        artefact_type=row.artefact_type,
        artefact_id=row.artefact_id,
        artefact_version=row.artefact_version,
        requested_by=row.requested_by,
        status=row.status,
        decided_by=row.decided_by,
        decision=row.decision,
        comments=row.comments,
        decided_at=row.decided_at.isoformat() + "Z" if row.decided_at else None,
        created_at=row.created_at.isoformat() + "Z",
    )


@router.get("", response_model=list[ApprovalOut])
def list_approvals(status: str | None = None,
                   user: User = Depends(require_permission("approval:list")),
                   db: Session = Depends(get_db)) -> list[ApprovalOut]:
    query = select(ApprovalRequest).order_by(ApprovalRequest.created_at.desc())
    if status:
        query = query.where(ApprovalRequest.status == status)
    return [_serialize(r) for r in db.scalars(query).all()]


@router.post("", response_model=ApprovalOut, status_code=201)
def create_approval_request(
    payload: ApprovalRequestIn,
    user: User = Depends(require_permission("approval:request")),
    db: Session = Depends(get_db),
) -> ApprovalOut:
    policy = db.scalar(
        select(ApprovalPolicy).where(
            ApprovalPolicy.action_key == payload.action_key,
            ApprovalPolicy.is_active.is_(True),
        )
    )
    if policy is None:
        raise PermissionDenied(
            f"No active approval policy for action '{payload.action_key}'. "
            "Approval fails closed: configure an approver policy before "
            "requesting approvals for this action (see docs/decision-register.md)."
        )

    artefact_version = payload.artefact_version
    if artefact_version is None:
        artefact_version = _current_artefact_version(db, payload)

    row = ApprovalRequest(
        id=str(uuid.uuid4()),
        tenant_id=DEFAULT_TENANT_ID,
        action_key=payload.action_key,
        artefact_type=payload.artefact_type,
        artefact_id=payload.artefact_id,
        artefact_version=artefact_version,
        requested_by=user.id,
        policy_version=policy.version_id,
    )
    db.add(row)
    db.flush()
    record(
        db,
        action="approval.requested",
        actor_id=user.id,
        tenant_id=user.tenant_id,
        target_type="approval_request",
        target_id=row.id,
        correlation_id=get_correlation_id(),
        details={
            "action_key": row.action_key,
            "artefact_type": row.artefact_type,
            "artefact_id": row.artefact_id,
            "artefact_version": row.artefact_version,
        },
    )
    return _serialize(row)


def _current_artefact_version(db: Session, payload: ApprovalRequestIn) -> int:
    if payload.artefact_type == "opportunity":
        from domain.sales.models import Opportunity

        opportunity = db.get(Opportunity, payload.artefact_id)
        if opportunity is None:
            raise NotFound(f"Opportunity {payload.artefact_id} not found.")
        return opportunity.version_id
    raise ValidationAppError(
        f"Unknown artefact type '{payload.artefact_type}'; supply "
        "artefact_version explicitly."
    )


@router.post("/{approval_id}/decide", response_model=ApprovalOut)
def decide_approval(
    approval_id: str,
    payload: DecideRequest,
    user: User = Depends(require_permission("approval:decide")),
    db: Session = Depends(get_db),
) -> ApprovalOut:
    row = db.get(ApprovalRequest, approval_id)
    if row is None:
        raise NotFound(f"Approval request {approval_id} not found.")
    if row.status != ApprovalStatus.PENDING:
        raise Conflict(
            f"Approval request is '{row.status}', not pending; "
            "only pending requests can be decided."
        )

    policy = db.scalar(
        select(ApprovalPolicy).where(ApprovalPolicy.action_key == row.action_key)
    )
    allowed_roles = (
        set(json.loads(policy.required_roles_json))
        if policy and policy.required_roles_json else set()
    )
    user_roles = {link.role_key for link in user.role_links}
    if not allowed_roles or not (user_roles & allowed_roles):
        record(
            db,
            action="approval.decision_denied",
            outcome=Outcome.DENIED,
            actor_id=user.id,
            target_type="approval_request",
            target_id=row.id,
            correlation_id=get_correlation_id(),
            details={"required_roles": sorted(allowed_roles),
                     "user_roles": sorted(user_roles)},
        )
        raise PermissionDenied(
            f"Deciding '{row.action_key}' requires one of roles "
            f"{sorted(allowed_roles)}."
        )
    if row.requested_by == user.id:
        raise PermissionDenied(
            "The requester may not approve their own request "
            "(separation of duties)."
        )
    if row.artefact_type == "opportunity":
        from domain.sales.models import Opportunity

        opportunity = db.get(Opportunity, row.artefact_id)
        if opportunity is None:
            raise NotFound("Artefact no longer exists.")
        if opportunity.version_id != row.artefact_version:
            raise Conflict(
                "Stale approval: the artefact changed after this request "
                "was created. Request a new approval against version "
                f"{opportunity.version_id}."
            )

    row.status = (
        ApprovalStatus.APPROVED if payload.decision == "approved"
        else ApprovalStatus.REJECTED
    )
    row.decision = payload.decision
    row.decided_by = user.id
    row.comments = payload.comments
    from domain.db import utcnow

    row.decided_at = utcnow()
    db.flush()
    record(
        db,
        action=f"approval.{row.status}",
        actor_id=user.id,
        tenant_id=user.tenant_id,
        target_type="approval_request",
        target_id=row.id,
        correlation_id=get_correlation_id(),
        details={"action_key": row.action_key,
                 "artefact_id": row.artefact_id},
    )
    return _serialize(row)
