"""Append-only audit event recorder.

Every meaningful action (login, state change, upload, approval, permission
denial, job run, workflow event) is recorded with actor, target, outcome and
correlation ID. The application never updates or deletes audit rows; details
are redacted before storage (blueprint section 11: tamper-evident events).
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from domain.audit.models import ActorType, AuditEvent, Outcome
from domain.db import DEFAULT_TENANT_ID, utcnow

_REDACT_KEY_MARKERS = ("password", "token", "secret", "authorization", "credential", "key")


def redact_details(details: dict[str, Any] | None) -> dict[str, Any] | None:
    """Drop any detail whose key looks like it could contain a secret."""
    if details is None:
        return None
    cleaned: dict[str, Any] = {}
    for k, v in details.items():
        if any(marker in k.lower() for marker in _REDACT_KEY_MARKERS):
            cleaned[k] = "[REDACTED]"
        else:
            cleaned[k] = v
    return cleaned


def record(
    db: Session,
    *,
    action: str,
    outcome: str = Outcome.SUCCESS,
    actor_type: str = ActorType.USER,
    actor_id: str | None = None,
    tenant_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    correlation_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append an audit event. The caller commits it with its transaction so the
    event and the business change are atomic."""
    event = AuditEvent(
        tenant_id=tenant_id or DEFAULT_TENANT_ID,
        occurred_at=utcnow(),
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        outcome=outcome,
        correlation_id=correlation_id,
        details_json=json.dumps(redact_details(details) or {}, ensure_ascii=False),
    )
    db.add(event)
    return event
