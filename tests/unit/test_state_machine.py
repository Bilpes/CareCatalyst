"""Unit tests: opportunity state machine (blueprint section 3)."""

from __future__ import annotations

import pytest

from domain.sales.models import (
    InvalidTransition,
    MissingBlockedContext,
    OpportunityStage,
    allowed_transitions,
    validate_transition,
)


def test_valid_lifecycle_path():
    path = [
        ("Draft", "Analysing"),
        ("Analysing", "Needs clarification"),
        ("Needs clarification", "Review required"),
        ("Review required", "Approved"),
        ("Approved", "In progress"),
        ("In progress", "Validating"),
        ("Validating", "Ready"),
        ("Ready", "Submitted"),
        ("Submitted", "Won"),
    ]
    for current, target in path:
        validate_transition(current, target)


def test_invalid_transition_rejected():
    with pytest.raises(InvalidTransition) as exc:
        validate_transition("Draft", "Won")
    assert "not allowed" in str(exc.value)


def test_unknown_stage_rejected():
    with pytest.raises(InvalidTransition):
        validate_transition("Draft", "Nonexistent stage")


def test_terminal_stages_are_final():
    for terminal in ("Won", "Lost", "Archived"):
        with pytest.raises(InvalidTransition):
            validate_transition(terminal, "Draft")


def test_blocked_requires_reason_owner_next_action():
    with pytest.raises(MissingBlockedContext) as exc:
        validate_transition(
            "Analysing", "Blocked",
            blocked_context={"reason": "waiting on client input"},
        )
    assert "owner" in str(exc.value) and "next_action" in str(exc.value)

    validate_transition(
        "Analysing", "Blocked",
        blocked_context={
            "reason": "waiting on client input",
            "owner": "user-id",
            "next_action": "call client by Friday",
        },
    )


def test_unblock_requires_context_too():
    with pytest.raises(MissingBlockedContext):
        validate_transition("Blocked", "Analysing", blocked_context=None)
    validate_transition(
        "Blocked", "Analysing",
        blocked_context={
            "reason": "client responded",
            "owner": "user-id",
            "next_action": "resume analysis",
        },
    )


def test_allowed_transitions_listing():
    assert "Analysing" in allowed_transitions("Draft")
    assert allowed_transitions("Won") == []
    assert allowed_transitions("gibberish") == []


def test_all_stages_have_transition_entries():
    for stage in OpportunityStage:
        assert stage in OpportunityStage
        # TERMINAL stages map to empty sets; others are non-empty.
        if stage.value not in ("Won", "Lost", "Archived"):
            assert allowed_transitions(stage.value), stage
