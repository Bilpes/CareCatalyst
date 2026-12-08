"""Sales pursuit entities (SQL schema: sales) and the opportunity state machine.

State model follows blueprint section 3: explicit states such as
Draft -> Analysing -> Needs clarification -> Review required -> Approved ->
In progress -> Validating -> Ready -> Submitted -> Won/Lost/Archived, plus an
explicit Blocked state that must always carry a reason, an owner and a next
action. Transitions are recorded as audit events by the API layer so the
audit trail can reconstruct what happened and why.
"""

from __future__ import annotations

import enum
from datetime import date

from sqlalchemy import Date, ForeignKey, String, UnicodeText, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from domain.db import Base, TimestampMixin, VersionMixin, fk, schema_for

CONFIDENTIALITY_LEVELS = ("public", "synthetic", "internal", "confidential", "restricted")


class OpportunityStage(enum.StrEnum):
    DRAFT = "Draft"
    ANALYSING = "Analysing"
    NEEDS_CLARIFICATION = "Needs clarification"
    REVIEW_REQUIRED = "Review required"
    APPROVED = "Approved"
    IN_PROGRESS = "In progress"
    VALIDATING = "Validating"
    READY = "Ready"
    SUBMITTED = "Submitted"
    WON = "Won"
    LOST = "Lost"
    ARCHIVED = "Archived"
    BLOCKED = "Blocked"


TERMINAL_STAGES = {OpportunityStage.WON, OpportunityStage.LOST, OpportunityStage.ARCHIVED}

# Allowed transitions. "Blocked" is reachable from every non-terminal stage and
# can return to any non-terminal stage (the audit event records where it went).
TRANSITIONS: dict[OpportunityStage, frozenset[OpportunityStage]] = {
    OpportunityStage.DRAFT: frozenset(
        {OpportunityStage.ANALYSING, OpportunityStage.BLOCKED, OpportunityStage.ARCHIVED}
    ),
    OpportunityStage.ANALYSING: frozenset(
        {OpportunityStage.NEEDS_CLARIFICATION, OpportunityStage.REVIEW_REQUIRED,
         OpportunityStage.BLOCKED, OpportunityStage.ARCHIVED}
    ),
    OpportunityStage.NEEDS_CLARIFICATION: frozenset(
        {OpportunityStage.ANALYSING, OpportunityStage.REVIEW_REQUIRED,
         OpportunityStage.BLOCKED, OpportunityStage.ARCHIVED}
    ),
    OpportunityStage.REVIEW_REQUIRED: frozenset(
        {OpportunityStage.APPROVED, OpportunityStage.NEEDS_CLARIFICATION,
         OpportunityStage.BLOCKED, OpportunityStage.ARCHIVED}
    ),
    OpportunityStage.APPROVED: frozenset(
        {OpportunityStage.IN_PROGRESS, OpportunityStage.NEEDS_CLARIFICATION,
         OpportunityStage.BLOCKED, OpportunityStage.ARCHIVED}
    ),
    OpportunityStage.IN_PROGRESS: frozenset(
        {OpportunityStage.VALIDATING, OpportunityStage.NEEDS_CLARIFICATION,
         OpportunityStage.BLOCKED, OpportunityStage.ARCHIVED}
    ),
    OpportunityStage.VALIDATING: frozenset(
        {OpportunityStage.READY, OpportunityStage.IN_PROGRESS,
         OpportunityStage.BLOCKED, OpportunityStage.ARCHIVED}
    ),
    OpportunityStage.READY: frozenset(
        {OpportunityStage.SUBMITTED, OpportunityStage.IN_PROGRESS,
         OpportunityStage.BLOCKED, OpportunityStage.ARCHIVED}
    ),
    OpportunityStage.SUBMITTED: frozenset(
        {OpportunityStage.WON, OpportunityStage.LOST,
         OpportunityStage.NEEDS_CLARIFICATION, OpportunityStage.ARCHIVED}
    ),
    OpportunityStage.BLOCKED: frozenset(
        {OpportunityStage.DRAFT, OpportunityStage.ANALYSING,
         OpportunityStage.NEEDS_CLARIFICATION, OpportunityStage.REVIEW_REQUIRED,
         OpportunityStage.APPROVED, OpportunityStage.IN_PROGRESS,
         OpportunityStage.VALIDATING, OpportunityStage.READY}
    ),
    OpportunityStage.WON: frozenset(),
    OpportunityStage.LOST: frozenset(),
    OpportunityStage.ARCHIVED: frozenset(),
}


class InvalidTransition(Exception):
    """Raised when a stage change is not permitted by the state machine."""


class MissingBlockedContext(Exception):
    """Entering or leaving Blocked requires reason, owner and next action."""


def validate_transition(current: str, target: str, *, blocked_context: dict | None = None) -> None:
    """Validate a stage transition against the blueprint state model.

    Raises InvalidTransition or MissingBlockedContext with an actionable
    message. Deterministic business rule: never delegated to an LLM.
    """
    try:
        cur = OpportunityStage(current)
        tgt = OpportunityStage(target)
    except ValueError as exc:
        raise InvalidTransition(f"Unknown stage. Known stages: "
                                 f"{[s.value for s in OpportunityStage]}") from exc

    if tgt not in TRANSITIONS[cur]:
        allowed = sorted(t.value for t in TRANSITIONS[cur])
        raise InvalidTransition(
            f"Transition '{current}' -> '{target}' is not allowed. "
            f"Allowed from '{current}': {allowed}."
        )

    if tgt is OpportunityStage.BLOCKED or cur is OpportunityStage.BLOCKED:
        ctx = blocked_context or {}
        missing = [f for f in ("reason", "owner", "next_action")
                   if not str(ctx.get(f) or "").strip()]
        if missing:
            raise MissingBlockedContext(
                "Blocked-state context is incomplete: "
                f"missing {missing}. A blocked state must include a reason, "
                "an owner and a next action (blueprint section 3)."
            )


def allowed_transitions(current: str) -> list[str]:
    try:
        cur = OpportunityStage(current)
    except ValueError:
        return []
    return sorted(t.value for t in TRANSITIONS[cur])


class Account(TimestampMixin, VersionMixin, Base):
    __tablename__ = "accounts"
    __table_args__ = {"schema": schema_for("sales")}

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    industry: Mapped[str | None] = mapped_column(String(128))
    notes: Mapped[str | None] = mapped_column(UnicodeText)


class Opportunity(TimestampMixin, VersionMixin, Base):
    __tablename__ = "opportunities"
    __table_args__ = (
        UniqueConstraint("account_id", "title", name="uq_opportunities_account_title"),
        {"schema": schema_for("sales")},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    account_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey(fk("sales.accounts.id")), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(UnicodeText)
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="Draft", index=True)
    confidentiality: Mapped[str] = mapped_column(String(32), nullable=False, default="internal")
    owner_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey(fk("core.users.id")), nullable=True, index=True
    )
    deadline: Mapped[date | None] = mapped_column(Date)
    # Blocked-state context (blueprint section 3): reason, owner, next action.
    blocked_reason: Mapped[str | None] = mapped_column(UnicodeText)
    blocked_owner_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey(fk("core.users.id")), nullable=True
    )
    blocked_next_action: Mapped[str | None] = mapped_column(UnicodeText)
