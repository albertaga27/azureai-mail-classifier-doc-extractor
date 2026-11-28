import base64
import asyncio
import json
import sqlite3
import uuid
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from email_intake.api import create_app
from email_intake.models import Decision
from email_intake.worker import tick
from conftest import ingest, mime


def client(resources, host="127.0.0.1"):
    return TestClient(create_app(lambda: resources), client=(host, 50000))


def test_api_uses_generic_email_intake_title(resources):
    assert client(resources).get("/openapi.json").json()["info"]["title"] == "Email intake case API"


def test_api_lifespan_reuses_and_closes_its_owned_resources(resources):
    calls = []

    def factory():
        calls.append(True)
        return resources

    with TestClient(create_app(factory), client=("127.0.0.1", 50000)) as api:
        assert api.get("/health").status_code == 200
        assert api.get("/cases").status_code == 200
        assert len(calls) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        resources.store.connection.execute("SELECT 1")


def test_unexpected_api_failures_do_not_log_raw_exception_content(resources, monkeypatch, caplog):
    def fail(*args):
        raise ValueError("synthetic-private-evidence-content")

    monkeypatch.setattr(resources.service, "list_cases", fail)
    api = TestClient(create_app(lambda: resources), client=("127.0.0.1", 50000), raise_server_exceptions=False)
    assert api.get("/cases").status_code == 500
    assert "error_type=ValueError" in caplog.text
    assert "synthetic-private-evidence-content" not in caplog.text


def test_synthetic_upload_status_and_review_api(resources):
    api = client(resources)
    response = api.post("/fixtures/messages", json={
        "raw_mime_base64": base64.b64encode(mime()).decode(), "synthetic": True,
    })
    assert response.status_code == 202
    tick(resources)
    cases = api.get("/cases").json()["items"]
    case = cases[0]
    result = api.post(f"/cases/{case['id']}/decisions", json={
        "event_id": str(uuid.uuid4()), "expected_version": case["version"],
        "documents_sufficient": True, "note": "Reviewed synthetic pack",
    })
    assert result.status_code == 202 and result.json()["state"] == "pending"
    tick(resources)
    assert api.get(f"/cases/{case['id']}").json()["status"] == "ready_for_handoff"
    assert api.get(f"/cases/{case['id']}/handoff").json()["registered_claim"] is False
    documents = api.get(f"/cases/{case['id']}/documents").json()["items"]
    assert api.get(f"/cases/{case['id']}/documents/{documents[0]['document_id']}").content
    assert api.get(f"/cases/unknown/documents/{documents[0]['document_id']}").status_code == 404


def test_local_api_denies_non_loopback_and_non_synthetic_upload(resources):
    assert client(resources, "192.0.2.1").get("/cases").status_code == 403
    assert client(resources).post("/fixtures/messages", json={
        "raw_mime_base64": base64.b64encode(mime()).decode(), "synthetic": False,
    }).status_code == 403


def test_stale_request_and_bad_base64_are_not_successes(resources):
    api = client(resources)
    case_id = ingest(resources)
    response = api.post(f"/cases/{case_id}/retry", json={
        "event_id": str(uuid.uuid4()), "expected_version": 1, "note": "Stale request",
    })
    assert response.status_code == 412
    assert api.post("/fixtures/messages", json={"raw_mime_base64": "not-base64", "synthetic": True}).status_code == 422


def test_public_doc_ids_cannot_access_other_case_evidence(resources):
    first = ingest(resources)
    second = ingest(resources, mime("separate", case_type="OD Theft"))
    api = client(resources)
    document_id = api.get(f"/cases/{first}/documents").json()["items"][0]["document_id"]
    assert api.get(f"/cases/{second}/documents/{document_id}").status_code == 404


def test_actual_functions_asgi_adapter_requires_local_test_token(resources):
    import azure.functions as func

    token = "synthetic-test-token-not-a-real-credential"
    resources.settings = replace(resources.settings, local_durable=True, local_api_token=token)
    middleware = func.AsgiMiddleware(create_app(lambda: resources))
    unauthorized = func.HttpRequest("GET", "http://localhost/health", body=b"")
    assert asyncio.run(middleware.handle_async(unauthorized)).status_code == 401
    authorized = func.HttpRequest(
        "GET", "http://localhost/health", headers={"Authorization": f"Bearer {token}"}, body=b"",
    )
    assert asyncio.run(middleware.handle_async(authorized)).status_code == 200


def test_azure_authentication_fails_closed_and_validates_roles(resources, monkeypatch):
    resources.settings = replace(resources.settings, mode="azure", tenant_id="expected-tenant")
    api = client(resources)
    assert api.get("/cases").status_code == 503
    monkeypatch.setenv("WEBSITE_AUTH_ENABLED", "true")
    assert api.get("/cases").status_code == 401
    for principal in ([], {"claims": [{"typ": "oid", "val": "reviewer"}]}):
        encoded = base64.b64encode(json.dumps(principal).encode()).decode()
        assert api.get("/cases", headers={"x-ms-client-principal": encoded}).status_code in (401, 403)
    principal = {"claims": [
        {"typ": "oid", "val": "reviewer"}, {"typ": "tid", "val": "expected-tenant"},
        {"typ": "roles", "val": "Claims.Reviewer"},
    ]}
    encoded = base64.b64encode(json.dumps(principal).encode()).decode()
    assert api.get("/cases", headers={"x-ms-client-principal": encoded}).status_code == 200
