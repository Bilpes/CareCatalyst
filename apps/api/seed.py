"""Idempotent seed: roles, permissions, role mappings, approval policy and
the platform admin user. Run by the migrator container on first boot and safe
to re-run (upserts only; no fabricated business data — SYNTHETIC/TEST DATA
rules from the Production Readiness addendum apply to fixtures, not seeds)."""

from __future__ import annotations

import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from domain.approvals.models import ApprovalAction, ApprovalPolicy
from domain.core.models import (
    Permission,
    Role,
    RolePermission,
    SystemSetting,
    User,
    UserRole,
)
from domain.db import DEFAULT_TENANT_ID
from services.auth.passwords import hash_password

logger = logging.getLogger("carecatalyst.seed")

PERMISSIONS: dict[str, str] = {
    "opportunity:create": "Create opportunities",
    "opportunity:read": "View opportunities and their documents",
    "opportunity:update": "Edit opportunity details",
    "opportunity:transition": "Change opportunity stage",
    "document:upload": "Upload source documents",
    "document:read": "View and download source documents",
    "approval:request": "Request approvals",
    "approval:list": "View approval requests",
    "approval:decide": "Decide approval requests (per policy roles)",
    "audit:read": "Read the audit trail",
    "admin:manage": "Platform administration (users, settings)",
}

ROLES: dict[str, tuple[str, list[str]]] = {
    "admin": ("Platform Administrator", list(PERMISSIONS)),
    "ceo": ("CEO / Country Head", [
        "opportunity:read", "opportunity:transition", "document:read",
        "approval:request", "approval:list", "approval:decide", "audit:read",
    ]),
    "sales": ("Sales / Business Development", [
        "opportunity:create", "opportunity:read", "opportunity:update",
        "opportunity:transition", "document:upload", "document:read",
        "approval:request", "approval:list",
    ]),
    "business_analyst": ("Business Analyst / Product Owner", [
        "opportunity:read", "document:upload", "document:read", "approval:list",
    ]),
    "solution_architect": ("Solution Architect / Tech Lead", [
        "opportunity:read", "document:upload", "document:read", "approval:list",
        "audit:read",
    ]),
    "delivery_manager": ("Delivery Manager", [
        "opportunity:read", "approval:list",
    ]),
    "hr_capability_lead": ("HR / Capability Lead", [
        "opportunity:read", "approval:list",
    ]),
    "engineer": ("Engineer / QA / UX", [
        "opportunity:read", "document:upload", "document:read",
    ]),
}

APPROVAL_POLICIES = {
    ApprovalAction.OPPORTUNITY_SUBMIT: (
        "Approve moving an opportunity to the Submitted stage",
        ["ceo", "admin"],
    ),
}


def seed(db: Session, *, admin_email: str, admin_name: str,
         admin_password: str) -> None:
    # Roles + permissions + mappings
    for key, description in PERMISSIONS.items():
        db.merge(Permission(key=key, description=description))
    for role_key, (name, _permission_keys) in ROLES.items():
        db.merge(Role(key=role_key, name=name, description=name))
    db.flush()
    for role_key, (_, permission_keys) in ROLES.items():
        for permission_key in permission_keys:
            db.merge(RolePermission(role_key=role_key,
                                    permission_key=permission_key))
    db.flush()

    # Approval policies (fail-closed defaults; adjustable later via UI/API)
    for action_key, (name, roles) in APPROVAL_POLICIES.items():
        existing = db.scalar(
            select(ApprovalPolicy).where(ApprovalPolicy.action_key == action_key)
        )
        if existing is None:
            db.add(
                ApprovalPolicy(
                    id=str(uuid.uuid4()),
                    tenant_id=DEFAULT_TENANT_ID,
                    action_key=action_key,
                    name=name,
                    required_roles_json=json.dumps(roles),
                    is_active=True,
                )
            )
    db.flush()

    # Platform admin (upsert: password only set on first creation)
    admin = db.scalar(select(User).where(User.email == admin_email.lower()))
    if admin is None:
        admin = User(
            id=str(uuid.uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            email=admin_email.lower(),
            password_hash=hash_password(admin_password),
            full_name=admin_name,
        )
        db.add(admin)
        db.flush()
        db.add(UserRole(user_id=admin.id, role_key="admin"))
        logger.info("seeded platform admin user %s", admin_email)
    else:
        admin.is_active = True
        if "admin" not in {link.role_key for link in admin.role_links}:
            db.add(UserRole(user_id=admin.id, role_key="admin"))

    db.merge(SystemSetting(key="seed.completed_at", value_json='{"v": 1}'))
    db.commit()
    logger.info("seed complete: %s roles, %s permissions, approval policies set",
                len(ROLES), len(PERMISSIONS))
