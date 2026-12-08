"""Integration tests: document upload, duplicate detection, ingestion job and
the honest "pending parsing" status."""

from __future__ import annotations

import uuid

from conftest import run_jobs_once


def create_opportunity(client):
    response = client.post(
        "/api/opportunities",
        json={"title": f"Doc test {uuid.uuid4().hex[:8]}",
              "client_name": "Doc Test Client"},
    )
    assert response.status_code == 201
    return response.json()


def test_upload_and_ingestion_lands_in_pending_parsing(app, sales_client):
    opportunity = create_opportunity(sales_client)
    upload = sales_client.post(
        f"/api/opportunities/{opportunity['id']}/documents",
        files={"file": ("rfp.txt",
                        b"SYNTHETIC / TEST DATA - request for proposal body",
                        "text/plain")},
    )
    assert upload.status_code == 201, upload.text
    body = upload.json()
    assert body["duplicate_detected"] is False
    assert body["document"]["extraction_status"] == "uploaded"
    assert body["job_id"]

    # Job is queued; the background worker is disabled in tests, so run it
    # synchronously once.
    run_jobs_once(app)

    status = sales_client.get(f"/api/jobs/{body['job_id']}").json()
    assert status["status"] == "completed"
    assert "Phase 2" in status["result"]["note"]

    document = sales_client.get(
        f"/api/documents/{body['document']['id']}"
    ).json()
    assert document["extraction_status"] == "pending_parsing"


def test_duplicate_upload_detected_by_content_hash(app, sales_client):
    opportunity = create_opportunity(sales_client)
    content = (b"SYNTHETIC / TEST DATA - identical bytes upload twice "
               + uuid.uuid4().hex.encode())
    first = sales_client.post(
        f"/api/opportunities/{opportunity['id']}/documents",
        files={"file": ("a.txt", content, "text/plain")},
    )
    assert first.status_code == 201
    second = sales_client.post(
        f"/api/opportunities/{opportunity['id']}/documents",
        files={"file": ("a-renamed-copy.txt", content, "text/plain")},
    )
    assert second.status_code == 201
    body = second.json()
    assert body["duplicate_detected"] is True
    assert body["document"]["id"] == first.json()["document"]["id"]
    assert body["job_id"] is None


def test_upload_rejects_disallowed_extension(app, sales_client):
    opportunity = create_opportunity(sales_client)
    response = sales_client.post(
        f"/api/opportunities/{opportunity['id']}/documents",
        files={"file": ("payload.exe", b"MZ...", "application/octet-stream")},
    )
    assert response.status_code == 422
    assert "not allowed" in response.json()["error"]["message"]


def test_upload_rejects_wrong_signature(app, sales_client):
    opportunity = create_opportunity(sales_client)
    response = sales_client.post(
        f"/api/opportunities/{opportunity['id']}/documents",
        files={"file": ("fake.pdf", b"this is not a pdf", "application/pdf")},
    )
    assert response.status_code == 422
    assert "PDF signature" in response.json()["error"]["message"]


def test_upload_requires_permission(app, client, admin_client):
    # anonymous
    opportunity = create_opportunity(admin_client)
    anonymous = client.post(
        f"/api/opportunities/{opportunity['id']}/documents",
        files={"file": ("rfp.txt", b"SYNTHETIC", "text/plain")},
    )
    assert anonymous.status_code == 401


def test_document_download_roundtrip(app, sales_client):
    opportunity = create_opportunity(sales_client)
    content = b"SYNTHETIC / TEST DATA - download roundtrip content"
    upload = sales_client.post(
        f"/api/opportunities/{opportunity['id']}/documents",
        files={"file": ("dl.txt", content, "text/plain")},
    ).json()

    download = sales_client.get(f"/api/documents/{upload['document']['id']}/download")
    assert download.status_code == 200
    assert download.content == content


def test_classification_inheritance_from_opportunity(app, sales_client):
    response = sales_client.post(
        "/api/opportunities",
        json={"title": f"Conf test {uuid.uuid4().hex[:6]}",
              "client_name": "Class Test Ltd",
              "confidentiality": "confidential"},
    )
    assert response.status_code == 201
    opportunity = response.json()
    upload = sales_client.post(
        f"/api/opportunities/{opportunity['id']}/documents",
        files={"file": ("secret.txt", b"SYNTHETIC confidential doc",
                        "text/plain")},
    ).json()
    # Upload inherits the opportunity's confidentiality by default.
    assert upload["document"]["classification"] == "confidential"
