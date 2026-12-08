"""Admin endpoints: user management (Phase 1 minimum viable set)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.correlation import get_correlation_id
from apps.api.deps import get_db, require_permission
from apps.api.errors import NotFound, ValidationAppError
from domain.core.models import Role, User, UserRole
from domain.db import DEFAULT_TENANT_ID
from services.audit.recorder import record
from services.auth import sessions as auth_sessions
from services.auth.passwords import hash_password

router = APIRouter(prefix="/api/admin", tags=["admin"])


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=255)
    roles: list[str] = Field(min_length=1)


class UserUpdate(BaseModel):
    is_active: bool | None = None
    roles: list[str] | None = None
    full_name: str | None = Field(default=None, min_length=2, max_length=255)


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    is_active: bool
    roles: list[str]


def _serialize(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        roles=sorted(link.role_key for link in user.role_links),
    )


def _validate_roles(db: Session, roles: list[str]) -> None:
    existing = {r.key for r in db.scalars(select(Role)).all()}
    unknown = set(roles) - existing
    if unknown:
        raise ValidationAppError(
            f"Unknown roles: {sorted(unknown)}. Known roles: {sorted(existing)}."
        )


@router.get("/users", response_model=list[UserOut])
def list_users(user: User = Depends(require_permission("admin:manage")),
               db: Session = Depends(get_db)) -> list[UserOut]:
    return [_serialize(u) for u in
            db.scalars(select(User).order_by(User.created_at)).all()]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(
    payload: UserCreate,
    user: User = Depends(require_permission("admin:manage")),
    db: Session = Depends(get_db),
) -> UserOut:
    _validate_roles(db, payload.roles)
    if db.scalar(select(User).where(User.email == payload.email.lower())):
        raise ValidationAppError("A user with this email already exists.")
    new_user = User(
        id=str(uuid.uuid4()),
        tenant_id=DEFAULT_TENANT_ID,
        email=payload.email.lower(),
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
    )
    db.add(new_user)
    db.flush()
    for role_key in set(payload.roles):
        db.add(UserRole(user_id=new_user.id, role_key=role_key))
    db.flush()
    record(
        db,
        action="admin.user_created",
        actor_id=user.id,
        tenant_id=user.tenant_id,
        target_type="user",
        target_id=new_user.id,
        correlation_id=get_correlation_id(),
        details={"email": new_user.email, "roles": sorted(set(payload.roles))},
    )
    return _serialize(new_user)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: str,
    payload: UserUpdate,
    user: User = Depends(require_permission("admin:manage")),
    db: Session = Depends(get_db),
) -> UserOut:
    target = db.get(User, user_id)
    if target is None:
        raise NotFound(f"User {user_id} not found.")
    if payload.roles is not None:
        _validate_roles(db, payload.roles)
        target.role_links.clear()
        for role_key in set(payload.roles):
            db.add(UserRole(user_id=target.id, role_key=role_key))
    if payload.full_name is not None:
        target.full_name = payload.full_name
    if payload.is_active is not None:
        target.is_active = payload.is_active
        if not payload.is_active:
            auth_sessions.revoke_all_user_sessions(db, target.id)
    db.flush()
    record(
        db,
        action="admin.user_updated",
        actor_id=user.id,
        tenant_id=user.tenant_id,
        target_type="user",
        target_id=target.id,
        correlation_id=get_correlation_id(),
        details={
            "is_active": target.is_active,
            "roles": sorted(link.role_key for link in target.role_links),
        },
    )
    return _serialize(target)
