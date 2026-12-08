"""Integration tests: opportunity lifecycle and the submit approval gate."""

from __future__ import annotations

import uuid


def create_opportunity(client, title=None):
    response = client.post(
        "/api/opportunities",
        json={
            "title": title or f"Test opportunity {uuid.uuid4().hex[:8]}",
            "client_name": "Test Client Ltd",
            "description": "SYNTHETIC / TEST DATA - opportunity for tests",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_and_list_opportunities(app, sales_client, engineer_client):
    created = create_opportunity(sales_client)
    assert created["stage"] == "Draft"
    assert created["client_name"] == "Test Client Ltd"
    assert created["version"] == 1

    listing = sales_client.get("/api/opportunities")
    assert listing.status_code == 200
    assert any(o["id"] == created["id"] for o in listing.json())

    detail = sales_client.get(f"/api/opportunities/{created['id']}")
    assert detail.status_code == 200
    allowed = detail.json()["allowed_transitions"]
    assert "Analysing" in allowed
    assert "Won" not in allowed  # Draft cannot jump to Won


def test_invalid_confidentiality_rejected(sales_client):
    response = sales_client.post(
        "/api/opportunities",
        json={"title": "Bad classification", "confidentiality": "ultra-secret"},
    )
    assert response.status_code == 422


def test_stage_transitions_and_blocked_context(sales_client):
    opportunity = create_opportunity(sales_client)
    opp_id = opportunity["id"]

    ok = sales_client.post(
        f"/api/opportunities/{opp_id}/transitions",
        json={"to_stage": "Analysing"},
    )
    assert ok.status_code == 200
    assert ok.json()["stage"] == "Analysing"

    blocked_without_context = sales_client.post(
        f"/api/opportunities/{opp_id}/transitions",
        json={"to_stage": "Blocked"},
    )
    assert blocked_without_context.status_code == 422
    assert "reason" in blocked_without_context.json()["error"]["message"]

    blocked = sales_client.post(
        f"/api/opportunities/{opp_id}/transitions",
        json={
            "to_stage": "Blocked",
            "reason": "Awaiting signed NDA from client",
            "owner": "sales@example.com",
            "next_action": "Call the client contact on Monday",
        },
    )
    assert blocked.status_code == 200
    assert blocked.json()["blocked_reason"] == "Awaiting signed NDA from client"

    unblocked = sales_client.post(
        f"/api/opportunities/{opp_id}/transitions",
        json={
            "to_stage": "Analysing",
            "reason": "NDA received",
            "owner": "sales@example.com",
            "next_action": "Resume analysis",
        },
    )
    assert unblocked.status_code == 200
    assert unblocked.json()["blocked_reason"] is None


def test_submit_requires_approval_then_succeeds(app, admin_client, sales_client, ceo_client):
    opportunity = create_opportunity(sales_client)
    opp_id = opportunity["id"]

    # Walk the opportunity through the state machine to Ready.
    for stage in ("Analysing", "Review required", "Approved",
                  "In progress", "Validating", "Ready"):
        moved = sales_client.post(
            f"/api/opportunities/{opp_id}/transitions",
            json={"to_stage": stage},
        )
        assert moved.status_code == 200, (stage, moved.text)

    # 1. Direct submit is blocked with a clear, fail-closed message.
    denied = sales_client.post(
        f"/api/opportunities/{opp_id}/transitions",
        json={"to_stage": "Submitted"},
    )
    assert denied.status_code == 400
    assert "opportunity.submit" in denied.json()["error"]["message"]

    # 2. Sales requests approval for the CURRENT artefact version.
    request_response = sales_client.post(
        "/api/approvals",
        json={
            "action_key": "opportunity.submit",
            "artefact_type": "opportunity",
            "artefact_id": opp_id,
        },
    )
    assert request_response.status_code == 201, request_response.text
    approval_id = request_response.json()["id"]

    # 3. The requester may not approve their own request. The requester here
    # is a CEO-privilege user who DOES hold approval:decide, so the rejection
    # comes from the separation-of-duties rule, not a permission check.
    from conftest import make_user

    ceo_requester = make_user(app, admin_client, email="ceo.requester@example.com",
                              roles=["ceo"])
    ceo_requester.post(
        "/api/opportunities", json={"title": f"Separation {uuid.uuid4().hex[:6]}"}
    )
    own_request = ceo_requester.post(
        "/api/approvals",
        json={
            "action_key": "opportunity.submit",
            "artefact_type": "opportunity",
            "artefact_id": opp_id,
        },
    )
    assert own_request.status_code == 201
    self_decision = ceo_requester.post(
        f"/api/approvals/{own_request.json()['id']}/decide",
        json={"decision": "approved", "comments": "looking good"},
    )
    assert self_decision.status_code == 403
    assert "own request" in self_decision.json()["error"]["message"]

    # 4. A different CEO approves the ORIGINAL request.
    approved = ceo_client.post(
        f"/api/approvals/{approval_id}/decide",
        json={"decision": "approved", "comments": "cleared for submission"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    # 5. Submit now works.
    submitted = sales_client.post(
        f"/api/opportunities/{opp_id}/transitions",
        json={"to_stage": "Submitted"},
    )
    assert submitted.status_code == 200
    assert submitted.json()["stage"] == "Submitted"


def test_editing_invalidates_pending_approvals(app, sales_client, ceo_client):
    opportunity = create_opportunity(sales_client)
    opp_id = opportunity["id"]

    request_response = sales_client.post(
        "/api/approvals",
        json={
            "action_key": "opportunity.submit",
            "artefact_type": "opportunity",
            "artefact_id": opp_id,
        },
    )
    approval_id = request_response.json()["id"]

    # Any edit bumps the version and cancels the pending approval.
    patched = sales_client.patch(
        f"/api/opportunities/{opp_id}",
        json={"description": "updated description"},
    )
    assert patched.status_code == 200
    assert patched.json()["version"] == 2

    stale = ceo_client.post(
        f"/api/approvals/{approval_id}/decide",
        json={"decision": "approved"},
    )
    assert stale.status_code == 409
    assert "pending" in stale.json()["error"]["message"]

    # Walk to Ready and confirm submit is still blocked until a fresh
    # approval exists for the new version.
    for stage in ("Analysing", "Review required", "Approved",
                  "In progress", "Validating", "Ready"):
        assert sales_client.post(
            f"/api/opportunities/{opp_id}/transitions",
            json={"to_stage": stage},
        ).status_code == 200
    denied = sales_client.post(
        f"/api/opportunities/{opp_id}/transitions",
        json={"to_stage": "Submitted"},
    )
    assert denied.status_code == 400


def test_audit_trail_records_lifecycle(app, sales_client, ceo_client):
    opportunity = create_opportunity(sales_client)
    sales_client.post(
        f"/api/opportunities/{opportunity['id']}/transitions",
        json={"to_stage": "Analysing"},
    )
    trail = ceo_client.get(f"/api/opportunities/{opportunity['id']}/audit")
    assert trail.status_code == 200
    actions = [event["action"] for event in trail.json()]
    assert "opportunity.created" in actions
    assert "opportunity.stage_changed" in actions
