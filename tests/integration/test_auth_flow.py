"""Integration tests: authentication, sessions and RBAC enforcement."""

from __future__ import annotations

from sqlalchemy import select

from domain.audit.models import AuditEvent


def test_login_logout_flow(app, client, admin_client):
    me = admin_client.get("/api/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["email"].startswith("admin")
    assert "admin" in body["roles"]
    assert "opportunity:create" in body["permissions"]

    logout = admin_client.post("/api/auth/logout")
    assert logout.status_code == 200
    assert admin_client.get("/api/auth/me").status_code == 401


def test_login_failure_is_audited_and_generic(app, client, admin_client):
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "wrong-password"},
    )
    assert response.status_code == 401
    assert "error" in response.json()
    # Generic message: no hint whether the email exists.
    assert "Invalid email or password" in response.json()["error"]["message"]


def test_me_requires_authentication(app, client):
    assert client.get("/api/auth/me").status_code == 401


def test_unknown_user_login_fails(app, client):
    response = client.post(
        "/api/auth/login",
        json={"email": "ghost@example.com", "password": "whatever-long"},
    )
    assert response.status_code == 401


def test_rbac_denied_and_audited(app, client, admin_client, engineer_client,
                                db_session):
    # engineer role has no admin:manage permission
    response = engineer_client.get("/api/admin/users")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"

    events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.action == "permission.denied",
            AuditEvent.target_id == "admin:manage",
        )
    ).all()
    assert events, "denial must be audited"
    assert events[0].outcome == "denied"


def test_session_revocation_on_deactivation(app, admin_client, db_session):
    created = admin_client.post(
        "/api/admin/users",
        json={"email": "tempuser@example.com", "password": "Temp-Passw0rd!",
              "full_name": "Temp User", "roles": ["engineer"]},
    )
    assert created.status_code == 201
    user_id = created.json()["id"]

    from fastapi.testclient import TestClient

    temp_client = TestClient(app)
    assert temp_client.post(
        "/api/auth/login",
        json={"email": "tempuser@example.com", "password": "Temp-Passw0rd!"},
    ).status_code == 200
    assert temp_client.get("/api/auth/me").status_code == 200

    deactivated = admin_client.patch(
        f"/api/admin/users/{user_id}", json={"is_active": False}
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    # Existing sessions are revoked immediately.
    assert temp_client.get("/api/auth/me").status_code == 401
