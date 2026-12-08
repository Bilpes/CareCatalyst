"""FastAPI dependencies: DB sessions, current user and permission checks.

Authorisation is enforced server-side on every read and write (blueprint
section 11); denials are written to the audit trail with the actor and the
correlation ID.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from apps.api.correlation import get_correlation_id
from apps.api.errors import AuthRequired, PermissionDenied
from domain.audit.models import Outcome
from domain.core.models import User
from services.audit.recorder import record
from services.auth import sessions as auth_sessions


def get_db(request: Request) -> Iterator[Session]:
    db: Session = request.app.state.session_factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(request.app.state.session_cookie_name)
    user = auth_sessions.resolve_session(db, token)
    if user is None:
        raise AuthRequired("Authentication required. Log in via /api/auth/login.")
    return user


def require_permission(permission: str):
    """Dependency factory enforcing a permission key server-side."""

    def checker(request: Request, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)) -> User:
        permissions = request.app.state.user_permissions(db, user)
        if permission not in permissions:
            record(
                db,
                action="permission.denied",
                outcome=Outcome.DENIED,
                actor_id=user.id,
                tenant_id=user.tenant_id,
                target_type="permission",
                target_id=permission,
                correlation_id=get_correlation_id(),
                details={"path": request.url.path, "method": request.method},
            )
            db.commit()
            raise PermissionDenied(
                f"Permission '{permission}' is required for this action."
            )
        return user

    return checker
