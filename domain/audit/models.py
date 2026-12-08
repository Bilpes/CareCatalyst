"""Append-only audit trail (SQL schema: audit).

The application never issues UPDATE or DELETE against audit_events. Events
record actor, action, target, outcome, correlation ID and redacted details so
the trail can reconstruct what happened and why (blueprint section 3 and 11).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Integer, String, UnicodeText
from sqlalchemy.orm import Mapped, mapped_column

from domain.db import Base, schema_for, utcnow


class ActorType:
    USER = "user"
    SYSTEM = "system"
    JOB = "job"
    ANONYMOUS = "anonymous"


class Outcome:
    SUCCESS = "success"
    FAILURE = "failure"
    DENIED = "denied"


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = {"schema": schema_for("audit")}

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"), primary_key=True, autoincrement=True
    )
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(), nullable=False, default=utcnow, index=True
    )
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_type: Mapped[str | None] = mapped_column(String(64))
    target_id: Mapped[str | None] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # Redacted, non-secret details only (never prompts, tokens or credentials).
    details_json: Mapped[str | None] = mapped_column(UnicodeText)
