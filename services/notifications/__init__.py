"""Notifications: V1 is intentionally in-app / mock only.

No external email, chat or push is enabled. Real email delivery is an
approval-first workflow gated on company OAuth and IT approval (blueprint
v1.1, decision register: email platform = OPEN). The interface below keeps
the seam explicit so Phase 7+ can wire a real connector without touching
callers.
"""

from __future__ import annotations

import logging
import uuid

logger = logging.getLogger("carecatalyst.notifications")


class NotificationDisabled(Exception):
    """Raised when an external delivery channel is requested but not enabled."""


def send_email(*, to: list[str], subject: str, body: str,
               classification: str = "internal") -> dict:
    """Mock email sink: logs the draft and returns a deterministic result.

    External delivery stays disabled in V1: nothing leaves the machine.
    """
    if classification in ("confidential", "restricted"):
        # Still mock-only, but the attempt is flagged loudly for the audit
        # trail review when email goes live.
        logger.warning(
            "mock email sink received a %s-classified draft (not sent, "
            "external delivery disabled in V1)", classification,
        )
    message_id = f"mock-{uuid.uuid4()}"
    logger.info(
        "MOCK EMAIL to=%s subject=%r message_id=%s (delivery disabled in V1)",
        ",".join(to), subject, message_id,
    )
    return {"status": "mocked", "message_id": message_id, "provider": "mock"}
