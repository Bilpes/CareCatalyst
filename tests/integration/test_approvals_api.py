"""Integration tests: approval framework fails closed and binds to versions."""

from __future__ import annotations

import uuid


def test_approval_fails_closed_without_policy(app, sales_client):
    opportunity = sales_client.post(
        "/api/opportunities",
        json={"title": f"No policy test {uuid.uuid4().hex[:8]}"},
    ).json()
    response = sales_client.post(
        "/api/approvals",
        json={
            "action_key": "nonexistent.action",
            "artefact_type": "opportunity",
            "artefact_id": opportunity["id"],
        },
    )
    assert response.status_code == 403
    assert "No active approval policy" in response.json()["error"]["message"]


def test_approver_role_enforced(app, sales_client, engineer_client,
                                 admin_client, db_session):
    import json as _json

    opportunity = sales_client.post(
        "/api/opportunities",
        json={"title": f"Role gate test {uuid.uuid4().hex[:8]}"},
    ).json()
    request = sales_client.post(
        "/api/approvals",
        json={
            "action_key": "opportunity.submit",
            "artefact_type": "opportunity",
            "artefact_id": opportunity["id"],
        },
    ).json()

    # engineer role has neither the permission nor a policy role
    denied_by_permission = engineer_client.post(
        f"/api/approvals/{request['id']}/decide",
        json={"decision": "approved"},
    )
    assert denied_by_permission.status_code == 403
    assert "Permission" in denied_by_permission.json()["error"]["message"]

    # Narrow the policy to CEO-only; an admin (who HAS approval:decide) must
    # then be rejected by the policy role check.
    from sqlalchemy import select

    from domain.approvals.models import ApprovalPolicy

    policy = db_session.scalar(
        select(ApprovalPolicy).where(
            ApprovalPolicy.action_key == "opportunity.submit"
        )
    )
    policy.required_roles_json = _json.dumps(["ceo"])
    db_session.commit()

    denied_by_role = admin_client.post(
        f"/api/approvals/{request['id']}/decide",
        json={"decision": "approved"},
    )
    assert denied_by_role.status_code == 403
    assert "roles" in denied_by_role.json()["error"]["message"]


def test_approval_listing_and_flow(app, sales_client, ceo_client):
    opportunity = sales_client.post(
        "/api/opportunities",
        json={"title": f"List test {uuid.uuid4().hex[:8]}"},
    ).json()
    created = sales_client.post(
        "/api/approvals",
        json={
            "action_key": "opportunity.submit",
            "artefact_type": "opportunity",
            "artefact_id": opportunity["id"],
        },
    ).json()

    listing = ceo_client.get("/api/approvals", params={"status": "pending"})
    assert listing.status_code == 200
    assert any(item["id"] == created["id"] for item in listing.json())

    decision = ceo_client.post(
        f"/api/approvals/{created['id']}/decide",
        json={"decision": "approved", "comments": "approved in test"},
    )
    assert decision.status_code == 200
    assert decision.json()["status"] == "approved"
    assert decision.json()["decision"] == "approved"


def test_double_decision_rejected(app, sales_client, ceo_client):
    opportunity = sales_client.post(
        "/api/opportunities",
        json={"title": f"Double decision {uuid.uuid4().hex[:8]}"},
    ).json()
    created = sales_client.post(
        "/api/approvals",
        json={
            "action_key": "opportunity.submit",
            "artefact_type": "opportunity",
            "artefact_id": opportunity["id"],
        },
    ).json()
    assert ceo_client.post(
        f"/api/approvals/{created['id']}/decide",
        json={"decision": "approved"},
    ).status_code == 200
    second = ceo_client.post(
        f"/api/approvals/{created['id']}/decide",
        json={"decision": "rejected"},
    )
    assert second.status_code == 409


def test_health_endpoints(app, client):
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["components"]["database"]["status"] == "ok"
    assert body["components"]["llm"]["mock"]["status"] == "ok"
    assert body["integrations"], "integration mocked/live list must be present"

    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ok"


def test_correlation_id_header(app, client):
    response = client.get("/health")
    assert response.headers.get("X-Correlation-ID")
    supplied = "11111111-2222-3333-4444-555555555555"
    echoed = client.get("/health", headers={"X-Correlation-ID": supplied})
    assert echoed.headers["X-Correlation-ID"] == supplied
