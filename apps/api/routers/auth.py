"""Authentication endpoints: login, logout, current user."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.correlation import get_correlation_id
from apps.api.deps import get_current_user, get_db
from apps.api.errors import AuthRequired
from domain.audit.models import ActorType, Outcome
from domain.core.models import User
from services.audit.recorder import record
from services.auth import sessions as auth_sessions
from services.auth.passwords import verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    roles: list[str]
    permissions: list[str]


def _user_payload(request: Request, db: Session, user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        roles=sorted(link.role_key for link in user.role_links),
        permissions=sorted(request.app.state.user_permissions(db, user)),
    )


@router.post("/login", response_model=UserOut)
def login(payload: LoginRequest, request: Request, response: Response,
          db: Session = Depends(get_db)) -> UserOut:
    settings = request.app.state.settings
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    ok = bool(user and user.is_active
              and verify_password(payload.password, user.password_hash))
    if not ok:
        record(
            db,
            action="auth.login.failed",
            outcome=Outcome.FAILURE,
            actor_type=ActorType.ANONYMOUS,
            details={"email": payload.email.lower()},
            correlation_id=get_correlation_id(),
        )
        db.commit()
        time.sleep(0.3)  # constant small delay to slow brute-force attempts
        raise AuthRequired("Invalid email or password.")

    token, _session = auth_sessions.create_session(
        db,
        user=user,
        ttl_hours=settings.session_ttl_hours,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    record(
        db,
        action="auth.login.success",
        actor_id=user.id,
        tenant_id=user.tenant_id,
        correlation_id=get_correlation_id(),
        details={"email": user.email},
    )
    db.commit()
    response.set_cookie(
        request.app.state.session_cookie_name,
        token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=bool(request.app.state.app_config["session"]["secure"]),
    )
    return _user_payload(request, db, user)


@router.post("/logout")
def logout(request: Request, response: Response,
           db: Session = Depends(get_db)) -> dict:
    token = request.cookies.get(request.app.state.session_cookie_name)
    if token:
        user = auth_sessions.resolve_session(db, token)
        auth_sessions.revoke_session(db, token)
        record(
            db,
            action="auth.logout",
            actor_id=user.id if user else None,
            tenant_id=user.tenant_id if user else None,
            correlation_id=get_correlation_id(),
        )
        db.commit()
    response.delete_cookie(request.app.state.session_cookie_name)
    return {"status": "logged_out"}


@router.get("/me", response_model=UserOut)
def me(request: Request, user: User = Depends(get_current_user),
       db: Session = Depends(get_db)) -> UserOut:
    return _user_payload(request, db, user)
