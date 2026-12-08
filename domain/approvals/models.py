"""Human approval gates (SQL schema: approvals).

Approval policy fails CLOSED (blueprint v1.1, D-06): when no active policy
exists for an action key, the approval request is refused — the system never
silently presumes an approver.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UnicodeText
from sqlalchemy.orm import Mapped, mapped_column

from domain.db import Base, TimestampMixin, VersionMixin, fk, schema_for


class ApprovalAction:
    OPPORTUNITY_SUBMIT = "opportunity.submit"


class ApprovalStatus:
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class ApprovalPolicy(TimestampMixin, VersionMixin, Base):
    __tablename__ = "approval_policies"
    __table_args__ = {"schema": schema_for("approvals")}

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    action_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # JSON list of role keys allowed to decide. Empty list = misconfiguration;
    # the service fails closed on it.
    required_roles_json: Mapped[str] = mapped_column(UnicodeText, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ApprovalRequest(TimestampMixin, VersionMixin, Base):
    __tablename__ = "approval_requests"
    __table_args__ = {"schema": schema_for("approvals")}

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    action_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    artefact_type: Mapped[str] = mapped_column(String(64), nullable=False)
    artefact_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # Approval binds to the exact artefact version; any later edit makes the
    # request stale and it must be re-requested (content-hash binding rule).
    artefact_version: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_by: Mapped[str] = mapped_column(
        String(36), ForeignKey(fk("core.users.id")), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=ApprovalStatus.PENDING,
                                        index=True)
    decided_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey(fk("core.users.id")), nullable=True
    )
    decision: Mapped[str | None] = mapped_column(String(16))
    comments: Mapped[str | None] = mapped_column(UnicodeText)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime())
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
