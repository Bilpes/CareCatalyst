"""Agent/workflow operations entities (SQL schema: agents).

WorkflowRun / AgentEvent are the authoritative record of what the orchestrator
did, for the audit trail and the (Phase 6) activity timeline. The checkpoint
tables persist LangGraph checkpoints so long-running workflows can resume
durable state (custom SQLAlchemy checkpointer; ADR-0003).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    UnicodeText,
)
from sqlalchemy.orm import Mapped, mapped_column

from domain.db import Base, TimestampMixin, fk, schema_for


class WorkflowStatus:
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class WorkflowRun(TimestampMixin, Base):
    __tablename__ = "workflow_runs"
    __table_args__ = {"schema": schema_for("agents")}

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    workflow_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str | None] = mapped_column(String(64))
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=WorkflowStatus.PENDING)
    correlation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime())
    error: Mapped[str | None] = mapped_column(UnicodeText)


class AgentEvent(Base):
    __tablename__ = "agent_events"
    __table_args__ = {"schema": schema_for("agents")}

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer(), "sqlite"),
                                    primary_key=True, autoincrement=True)
    workflow_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey(fk("agents.workflow_runs.id")), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    agent: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str | None] = mapped_column(String(32))
    payload_json: Mapped[str | None] = mapped_column(UnicodeText)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)


class CheckpointRecord(Base):
    """LangGraph checkpoint blobs (custom SQL checkpointer, ADR-0003)."""

    __tablename__ = "checkpoints"
    __table_args__ = {"schema": schema_for("agents")}

    thread_id: Mapped[str] = mapped_column(String(150), primary_key=True)
    checkpoint_ns: Mapped[str] = mapped_column(String(150), primary_key=True,
                                               default="")
    checkpoint_id: Mapped[str] = mapped_column(String(150), primary_key=True)
    parent_checkpoint_id: Mapped[str | None] = mapped_column(String(150))
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    checkpoint: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    checkpoint_metadata: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class CheckpointWriteRecord(Base):
    __tablename__ = "checkpoint_writes"
    __table_args__ = {"schema": schema_for("agents")}

    thread_id: Mapped[str] = mapped_column(String(150), primary_key=True)
    checkpoint_ns: Mapped[str] = mapped_column(String(150), primary_key=True,
                                               default="")
    checkpoint_id: Mapped[str] = mapped_column(String(150), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(150), primary_key=True)
    idx: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    channel: Mapped[str] = mapped_column(String(150), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    task_path: Mapped[str | None] = mapped_column(String(512))
    blob: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
