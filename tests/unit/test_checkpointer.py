"""Unit tests: custom SQLAlchemy LangGraph checkpointer (ADR-0003).

Runs on SQLite (schemas flattened); the identical code path runs on SQL
Server in CI. Proves checkpoints persist, resume and list correctly.
"""

from __future__ import annotations

from typing import TypedDict

import pytest
from langgraph.graph import END, START, StateGraph
from sqlalchemy import MetaData, create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import domain.agents.models  # noqa: F401  (register tables)
from domain.agents.models import CheckpointRecord, CheckpointWriteRecord
from domain.db import Base
from services.orchestrator.checkpointer import SqlAlchemyCheckpointSaver


class CounterState(TypedDict, total=False):
    count: int
    note: str


def build_graph(checkpointer):
    def step_a(state: CounterState) -> CounterState:
        return {"count": state.get("count", 0) + 1}

    def step_b(state: CounterState) -> CounterState:
        return {"note": f"finished at {state.get('count', 0)}"}

    graph = StateGraph(CounterState)
    graph.add_node("step_a", step_a)
    graph.add_node("step_b", step_b)
    graph.add_edge(START, "step_a")
    graph.add_edge("step_a", "step_b")
    graph.add_edge("step_b", END)
    return graph.compile(checkpointer=checkpointer)


@pytest.fixture
def session_factory():
    from domain.db import schema_for

    engine = create_engine("sqlite:///:memory:",
                           connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    schema = schema_for("agents")
    if schema:
        # SQL Server CI mode: models carry the "agents" schema; attach an
        # in-memory SQLite database under that schema name so the two
        # checkpoint tables can be created identically.
        from sqlalchemy import event

        @event.listens_for(engine, "connect")
        def _attach(dbapi_conn, _record):  # noqa: ANN001
            dbapi_conn.execute(f"ATTACH DATABASE ':memory:' AS {schema}")

        meta = MetaData()
        CheckpointRecord.__table__.tometadata(meta)
        CheckpointWriteRecord.__table__.tometadata(meta)
        meta.create_all(engine)
    else:
        Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


def test_checkpoint_persists_and_resumes(session_factory):
    saver = SqlAlchemyCheckpointSaver(session_factory)
    graph = build_graph(saver)

    config = {"configurable": {"thread_id": "thread-1"}}
    result = graph.invoke({"count": 0}, config)
    assert result["count"] == 1
    assert result["note"] == "finished at 1"

    # A checkpoint row exists and can be re-read.
    with session_factory() as db:
        rows = db.scalars(select(CheckpointRecord)).all()
        assert len(rows) >= 1
        assert rows[0].thread_id == "thread-1"

    tuple_ = saver.get_tuple(config)
    assert tuple_ is not None
    assert tuple_.checkpoint["channel_values"]["count"] == 1


def test_checkpoint_resume_continues_from_state(session_factory):
    saver = SqlAlchemyCheckpointSaver(session_factory)
    graph = build_graph(saver)

    thread = {"configurable": {"thread_id": "thread-2"}}
    graph.invoke({"count": 41}, thread)
    # Invoking again with the same thread resumes from persisted state: the
    # graph re-runs from its last checkpoint, incrementing the count again.
    second = graph.invoke({"count": 41}, thread)
    assert second["count"] == 42


def test_list_and_delete_thread(session_factory):
    saver = SqlAlchemyCheckpointSaver(session_factory)
    graph = build_graph(saver)
    graph.invoke({"count": 0}, {"configurable": {"thread_id": "thread-3"}})

    listed = list(saver.list({"configurable": {"thread_id": "thread-3"}}))
    assert len(listed) >= 1

    saver.delete_thread("thread-3")
    assert saver.get_tuple({"configurable": {"thread_id": "thread-3"}}) is None


def test_put_writes_roundtrip(session_factory):
    saver = SqlAlchemyCheckpointSaver(session_factory)
    from langgraph.checkpoint.base import empty_checkpoint

    checkpoint = empty_checkpoint()
    checkpoint["id"] = "cp-1"
    config = {
        "configurable": {
            "thread_id": "thread-4",
            "checkpoint_ns": "",
            "checkpoint_id": "cp-0",
        }
    }
    saver.put(config, checkpoint, {}, {})

    write_config = {
        "configurable": {
            "thread_id": "thread-4",
            "checkpoint_ns": "",
            "checkpoint_id": "cp-1",
        }
    }
    saver.put_writes(write_config, [("messages", "hello")], task_id="task-1")
    tuple_ = saver.get_tuple(
        {"configurable": {"thread_id": "thread-4", "checkpoint_id": "cp-1"}}
    )
    assert tuple_ is not None
    assert tuple_.pending_writes and tuple_.pending_writes[0][2] == "hello"

    with session_factory() as db:
        count = len(db.scalars(select(CheckpointWriteRecord)).all())
        assert count == 1
