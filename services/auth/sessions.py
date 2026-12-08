"""Server-side sessions with hashed tokens and explicit revocation.

The raw session token lives only in the user's HttpOnly cookie; the database
stores its SHA-256 hash. Sessions expire and can be revoked on logout.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from domain.core.models import Permission, RolePermission, User, UserRole, UserSession
from domain.db import utcnow


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(
    db: Session,
    *,
    user: User,
    ttl_hours: int,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[str, UserSession]:
    token = secrets.token_urlsafe(32)
    expires = utcnow() + timedelta(hours=ttl_hours)
    row = UserSession(
        id=secrets.token_hex(16),
        user_id=user.id,
        token_hash=hash_token(token),
        expires_at=expires,
        last_seen_at=utcnow(),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.add(row)
    db.flush()
    return token, row


def resolve_session(db: Session, token: str) -> User | None:
    if not token:
        return None
    row = db.scalar(
        select(UserSession).where(
            UserSession.token_hash == hash_token(token),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > utcnow(),
        )
    )
    if row is None:
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    row.last_seen_at = utcnow()
    return user


def revoke_session(db: Session, token: str) -> bool:
    row = db.scalar(
        select(UserSession).where(
            UserSession.token_hash == hash_token(token),
            UserSession.revoked_at.is_(None),
        )
    )
    if row is None:
        return False
    row.revoked_at = utcnow()
    return True


def revoke_all_user_sessions(db: Session, user_id: str) -> int:
    rows = db.scalars(
        select(UserSession).where(
            UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
        )
    ).all()
    now = utcnow()
    for row in rows:
        row.revoked_at = now
    return len(rows)


def user_permissions(db: Session, user: User) -> set[str]:
    """Effective permission keys from all role memberships (server-side)."""
    return set(
        db.scalars(
            select(RolePermission.permission_key)
            .join(UserRole, UserRole.role_key == RolePermission.role_key)
            .join(Permission, Permission.key == RolePermission.permission_key)
            .where(UserRole.user_id == user.id)
        ).all()
    )
