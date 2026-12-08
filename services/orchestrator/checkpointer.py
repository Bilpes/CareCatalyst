"""Custom LangGraph checkpointer backed by SQL Server via SQLAlchemy.

LangGraph ships no official SQL Server saver, so CareCatalyst implements one
(confirmed build decision; ADR-0003). WorkflowRun/AgentEvent tables remain the
business-facing source of truth; these checkpoint tables persist raw graph
state so a long-running workflow can resume after a restart.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.serde.base import SerializerProtocol
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from domain.agents.models import CheckpointRecord, CheckpointWriteRecord


class SqlAlchemyCheckpointSaver(BaseCheckpointSaver):
    """Saves checkpoints and pending writes through a SQLAlchemy session
    factory. Works identically on SQL Server (production) and SQLite (tests)."""

    def __init__(self, session_factory: sessionmaker, *,
                 serde: SerializerProtocol | None = None) -> None:
        super().__init__(serde=serde or JsonPlusSerializer())
        self._session_factory = session_factory

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _ids(config: dict) -> tuple[str, str]:
        configurable = config.get("configurable", {})
        thread_id = configurable.get("thread_id", "")
        checkpoint_ns = configurable.get("checkpoint_ns", "")
        return thread_id, checkpoint_ns

    def _tuple(self, db: Session, row: CheckpointRecord,
               checkpoint_id: str) -> CheckpointTuple:
        writes = db.scalars(
            select(CheckpointWriteRecord)
            .where(
                CheckpointWriteRecord.thread_id == row.thread_id,
                CheckpointWriteRecord.checkpoint_ns == row.checkpoint_ns,
                CheckpointWriteRecord.checkpoint_id == checkpoint_id,
            )
            .order_by(CheckpointWriteRecord.task_id, CheckpointWriteRecord.idx)
        ).all()
        pending_writes = [
            (w.task_id, w.channel, self.serde.loads_typed((w.type, w.blob)))
            for w in writes
        ]
        config = {
            "configurable": {
                "thread_id": row.thread_id,
                "checkpoint_ns": row.checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }
        parent_config = None
        if row.parent_checkpoint_id:
            parent_config = {
                "configurable": {
                    "thread_id": row.thread_id,
                    "checkpoint_ns": row.checkpoint_ns,
                    "checkpoint_id": row.parent_checkpoint_id,
                }
            }
        return CheckpointTuple(
            config=config,
            checkpoint=self.serde.loads_typed((row.type, row.checkpoint)),
            metadata=self.serde.loads_typed(
                (row.type, row.checkpoint_metadata)
            ),
            parent_config=parent_config,
            pending_writes=pending_writes,
        )

    # ------------------------------------------------------------------- API
    def put(
        self,
        config: dict,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: Any,
    ) -> dict:
        thread_id, checkpoint_ns = self._ids(config)
        with self._session_factory() as db:
            db.execute(
                delete(CheckpointWriteRecord).where(
                    CheckpointWriteRecord.thread_id == thread_id,
                    CheckpointWriteRecord.checkpoint_ns == checkpoint_ns,
                    CheckpointWriteRecord.checkpoint_id == checkpoint["id"],
                )
            )
            cp_type, cp_bytes = self.serde.dumps_typed(checkpoint)
            md_type, md_bytes = self.serde.dumps_typed(metadata)
            row = db.get(CheckpointRecord, (thread_id, checkpoint_ns, checkpoint["id"]))
            if row is None:
                db.add(
                    CheckpointRecord(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint["id"],
                        parent_checkpoint_id=(
                            config.get("configurable", {}).get("checkpoint_id")
                        ),
                        type=cp_type,
                        checkpoint=cp_bytes,
                        checkpoint_metadata=md_bytes,
                    )
                )
            else:
                row.parent_checkpoint_id = (
                    config.get("configurable", {}).get("checkpoint_id")
                    or row.parent_checkpoint_id
                )
                row.type = cp_type
                row.checkpoint = cp_bytes
                row.checkpoint_metadata = md_bytes
            db.commit()
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    def put_writes(
        self,
        config: dict,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id, checkpoint_ns = self._ids(config)
        checkpoint_id = config.get("configurable", {}).get(
            "checkpoint_id", "pending"
        )
        with self._session_factory() as db:
            for idx, (channel, value) in enumerate(writes):
                w_type, w_blob = self.serde.dumps_typed(value)
                db.execute(
                    delete(CheckpointWriteRecord).where(
                        CheckpointWriteRecord.thread_id == thread_id,
                        CheckpointWriteRecord.checkpoint_ns == checkpoint_ns,
                        CheckpointWriteRecord.checkpoint_id == checkpoint_id,
                        CheckpointWriteRecord.task_id == task_id,
                        CheckpointWriteRecord.idx == idx,
                    )
                )
                db.add(
                    CheckpointWriteRecord(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint_id,
                        task_id=task_id,
                        idx=idx,
                        channel=channel,
                        type=w_type,
                        task_path=task_path or None,
                        blob=w_blob,
                    )
                )
            db.commit()

    def get_tuple(self, config: dict) -> CheckpointTuple | None:
        thread_id, checkpoint_ns = self._ids(config)
        checkpoint_id = config.get("configurable", {}).get("checkpoint_id")
        with self._session_factory() as db:
            query = select(CheckpointRecord).where(
                CheckpointRecord.thread_id == thread_id,
                CheckpointRecord.checkpoint_ns == checkpoint_ns,
            )
            if checkpoint_id:
                row = db.scalar(
                    query.where(CheckpointRecord.checkpoint_id == checkpoint_id)
                )
            else:
                row = db.scalar(
                    query.order_by(CheckpointRecord.checkpoint_id.desc()).limit(1)
                )
            if row is None:
                return None
            return self._tuple(db, row, row.checkpoint_id)

    def list(
        self,
        config: dict | None,
        *,
        filter: dict | None = None,
        before: dict | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        thread_id = (config or {}).get("configurable", {}).get("thread_id", "")
        with self._session_factory() as db:
            query = select(CheckpointRecord).where(
                CheckpointRecord.thread_id == thread_id
            )
            if before and before.get("configurable", {}).get("checkpoint_id"):
                query = query.where(
                    CheckpointRecord.checkpoint_id
                    < before["configurable"]["checkpoint_id"]
                )
            query = query.order_by(CheckpointRecord.checkpoint_id.desc())
            if limit:
                query = query.limit(limit)
            rows = db.scalars(query).all()
            for row in rows:
                yield self._tuple(db, row, row.checkpoint_id)

    def delete_thread(self, thread_id: str) -> None:
        with self._session_factory() as db:
            db.execute(
                delete(CheckpointRecord).where(CheckpointRecord.thread_id == thread_id)
            )
            db.execute(
                delete(CheckpointWriteRecord).where(
                    CheckpointWriteRecord.thread_id == thread_id
                )
            )
            db.commit()
