import base64
import hashlib
import io
import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

pytest.importorskip("langgraph")

from claim_assessment.models import ActionReview, Advice, Assessment, Citation, ClaimUpdate, EvidenceText, Recommendation
from claim_assessment.config import Settings
from claim_assessment.persistence import LocalClaimsStore
from claim_assessment.service import ClaimService
from claim_assessment.agents import FixtureAssessors
from claim_assessment.engine import Engine
from claim_assessment.evidence import EvidenceReader
from common.blobs import FileBlobs, get_json
from common.exceptions import CommandError, Conflict
from langgraph.checkpoint.sqlite import SqliteSaver
from fastapi.testclient import TestClient
from claim_assessment.api import create_app
from claim_assessment.resources import build_resources as build_claim_resources
from claim_assessment.package import package
from claim_assessment.seed import seed_payload
from claim_assessment.publish_functions import deployment_packages, publish
from claim_assessment.simulator import scenario
from claim_assessment.agents import AzureAssessors


def synthetic_seed_payload():
    directory = Path(__file__).parent / "fixtures/claim-evidence"
    catalog = (directory / "scenarios.json").read_bytes()
    names = {"scenarios.json": "application/json"}
    for update in json.loads(catalog).values():
        for document in update["documents"]:
            names[document["blob_name"]] = document["content_type"]
    return {"synthetic_only": True, "files": [
        {"name": name, "content": base64.b64encode((directory / name).read_bytes()).decode(),
         "sha256": hashlib.sha256((directory / name).read_bytes()).hexdigest(), "content_type": content_type}
        for name, content_type in names.items()
    ]}


def test_synthetic_seed_is_hash_verified_immutable_and_repeatable(tmp_path):
    payload = base64.b64encode(json.dumps(synthetic_seed_payload()).encode()).decode()
    blobs = FileBlobs(tmp_path)
    assert seed_payload(payload, blobs) == 3
    assert seed_payload(payload, blobs) == 3
    original = blobs.get("claims/DEMO-MOTOR-001/loss-report-v1.txt")
    blobs.put("claims/DEMO-MOTOR-001/loss-report-v1.txt", b"existing different evidence", "text/plain")
    with pytest.raises(Conflict):
        seed_payload(payload, blobs)
    assert blobs.get("claims/DEMO-MOTOR-001/loss-report-v1.txt") != original
    assert blobs.get("claims/DEMO-MOTOR-001/loss-report-v1.txt") == b"existing different evidence"


@pytest.mark.parametrize("problem", ["not_synthetic", "changed_hash", "unlisted_file"])
def test_synthetic_seed_rejects_untrusted_payload_before_any_writes(tmp_path, problem):
    payload = synthetic_seed_payload()
    if problem == "not_synthetic":
        payload["synthetic_only"] = False
    elif problem == "changed_hash":
        payload["files"][1]["sha256"] = "0" * 64
    else:
        payload["files"].append({"name": "unapproved.txt", "content": "", "sha256": hashlib.sha256(b"").hexdigest(), "content_type": "text/plain"})
    blobs = FileBlobs(tmp_path)
    with pytest.raises(ValueError):
        seed_payload(base64.b64encode(json.dumps(payload).encode()).decode(), blobs)
    assert not list(tmp_path.rglob("*"))


def test_private_function_packages_are_hash_verified_and_reject_private_paths():
    def artifact(extra=""):
        output = io.BytesIO()
        with ZipFile(output, "w") as archive:
            for name in ["function_app.py", "host.json", "requirements.txt"]:
                archive.writestr(name, "synthetic source")
            if extra:
                archive.writestr(extra, "must not publish")
        content = output.getvalue()
        return {"content": base64.b64encode(content).decode(), "sha256": hashlib.sha256(content).hexdigest()}

    payload = {name: artifact() for name in ["backend", "claimsintake", "claimssimulator"]}
    encoded = lambda: base64.b64encode(json.dumps(payload).encode()).decode()
    assert set(deployment_packages(encoded())) == set(payload)
    payload["backend"] = artifact(".env.private")
    with pytest.raises(ValueError, match="forbidden"):
        deployment_packages(encoded())
    payload["backend"] = artifact()
    payload["backend"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="integrity"):
        deployment_packages(encoded())


def test_private_function_publisher_uses_managed_identity_and_never_follows_redirects():
    credential = Mock()
    credential.get_token.return_value.token = "offline-publish-token"
    session = Mock()
    session.post.return_value = SimpleNamespace(status_code=202, json=lambda: "synthetic-deployment-1")
    session.get.return_value = SimpleNamespace(status_code=200, json=lambda: {"status": 4})
    publish("backend", "func-test.scm.azurewebsites.net", b"verified-zip", credential, session)
    assert session.post.call_args.args[0] == "https://func-test.scm.azurewebsites.net/api/publish?RemoteBuild=true"
    assert session.post.call_args.kwargs["allow_redirects"] is False
    assert session.post.call_args.kwargs["data"] == b"verified-zip"
    assert session.get.call_args.kwargs["allow_redirects"] is False
    credential.get_token.assert_called_with("https://management.azure.com/.default")
    with pytest.raises(ValueError, match="boundary"):
        publish("backend", "outside.invalid", b"zip", credential, session)
    session.post.return_value = SimpleNamespace(status_code=403, text="sensitive-response")
    with pytest.raises(RuntimeError, match="response withheld") as error:
        publish("backend", "func-test.scm.azurewebsites.net", b"zip", credential, session)
    assert "sensitive-response" not in str(error.value)


def update_payload(revision=1, event_id="synthetic-event-1"):
    return {
        "event_id": event_id, "correlation_id": "synthetic-correlation-1",
        "occurred_at": "2026-11-04T10:00:00Z", "synthetic": True,
        "snapshot": {"claim_id": "DEMO-MOTOR-001", "revision": revision, "facts": {
            "case_type": "OD Repair", "description": "Synthetic rear-end collision",
        }},
        "evidence_revision": revision, "documents": [{
            "document_id": "loss-report", "blob_name": "claims/DEMO-MOTOR-001/report.txt",
            "sha256": hashlib.sha256(b"Synthetic report").hexdigest(), "content_type": "text/plain",
        }],
    }


@pytest.mark.parametrize("fail_startup", [True, False])
def test_claim_resources_release_transports_on_close_or_partial_startup(monkeypatch, tmp_path, fail_startup):
    from claim_assessment import resources as module

    store = LocalClaimsStore(tmp_path / "claims.sqlite3")
    monkeypatch.setattr(module, "LocalClaimsStore", lambda path: store)
    session = Mock()
    monkeypatch.setattr("common.ocr.requests.Session", lambda: session)
    settings = replace(Settings(), data_dir=tmp_path, document_endpoint="https://synthetic.cognitiveservices.azure.com")
    if fail_startup:
        monkeypatch.setattr(module, "EvidenceReader", Mock(side_effect=RuntimeError("synthetic startup failure")))
        with pytest.raises(RuntimeError, match="synthetic startup failure"):
            module.build_resources(settings)
    else:
        module.build_resources(settings).close()
    session.close.assert_called_once()
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        store.connection.execute("SELECT 1")


def test_claim_api_lifespan_reuses_and_closes_its_owned_resources(tmp_path):
    resource = build_claim_resources(replace(Settings(), data_dir=tmp_path))
    calls = []

    def factory():
        calls.append(True)
        return resource

    with TestClient(create_app(factory=factory), client=("127.0.0.1", 50000)) as api:
        assert api.get("/health").status_code == 200
        assert api.get("/runs").status_code == 200
        assert len(calls) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        resource.service.store.connection.execute("SELECT 1")


def test_claim_update_is_source_neutral_and_business_duplicates_share_a_run():
    first = ClaimUpdate.model_validate(update_payload())
    repeated = ClaimUpdate.model_validate(update_payload(event_id="synthetic-redelivery"))
    assert first.run_id == repeated.run_id
    assert first.business_hash == repeated.business_hash
    assert first.run_id != ClaimUpdate.model_validate(update_payload(2)).run_id
    with pytest.raises(ValidationError):
        ClaimUpdate.model_validate({"subject": "Synthetic mail", "body": "Not a claim event"})


@pytest.mark.parametrize("blob_name", [
    "https://example.invalid/report.txt", "../report.txt", "/claims/DEMO-MOTOR-001/report.txt",
    "claims/OTHER/report.txt", "claims/DEMO-MOTOR-001/../OTHER/report.txt",
])
def test_claim_documents_reject_urls_traversal_and_cross_claim_references(blob_name):
    payload = update_payload()
    payload["documents"][0]["blob_name"] = blob_name
    with pytest.raises(ValidationError):
        ClaimUpdate.model_validate(payload)


def test_claim_update_requires_integrity_and_timezone():
    payload = update_payload()
    payload["documents"][0].pop("sha256")
    with pytest.raises(ValidationError):
        ClaimUpdate.model_validate(payload)
    payload = update_payload()
    payload["occurred_at"] = "2026-11-04T10:00:00"
    with pytest.raises(ValidationError):
        ClaimUpdate.model_validate(payload)


def test_action_edits_cannot_be_disguised_as_approval():
    with pytest.raises(ValidationError):
        ActionReview(decision="approve", note="Reviewed", edited_title="Changed")
    with pytest.raises(ValidationError):
        ActionReview(decision="edit", note="Reviewed")


@pytest.fixture
def claims_service(tmp_path):
    settings = replace(Settings(), data_dir=tmp_path)
    store = LocalClaimsStore(tmp_path / "claims.sqlite3")
    return ClaimService(settings, store)


def test_accepted_claim_events_are_persistent_idempotent_and_revision_safe(claims_service):
    update = ClaimUpdate.model_validate(update_payload())
    first = claims_service.accept(update)
    assert claims_service.accept(update) == first
    alias = ClaimUpdate.model_validate(update_payload(event_id="synthetic-other-event"))
    assert claims_service.accept(alias)["id"] == first["id"]
    reopened = ClaimService(claims_service.settings, LocalClaimsStore(claims_service.settings.data_dir / "claims.sqlite3"))
    assert len(reopened.runs()) == 1
    changed = update.model_copy(update={"evidence_revision": 2})
    with pytest.raises(CommandError, match="Event ID"):
        reopened.accept(changed)
    conflict = update_payload(event_id="conflicting-event")
    conflict["snapshot"]["facts"]["description"] = "Different content at the same revision"
    with pytest.raises(CommandError, match="revision already"):
        reopened.accept(ClaimUpdate.model_validate(conflict))


def test_out_of_order_claim_updates_cannot_replace_the_latest_revision(claims_service):
    newest = claims_service.accept(ClaimUpdate.model_validate(update_payload(2, "newest-event")))
    older = claims_service.accept(ClaimUpdate.model_validate(update_payload()))
    assert older["state"] == "superseded"
    assert claims_service.get(newest["caseId"], "claim").body["latest_run_id"] == newest["id"]
    assert not claims_service.acquire(older["caseId"], older["id"], "worker-1")
    assert claims_service.acquire(newest["caseId"], newest["id"], "worker-1")
    assert not claims_service.acquire(newest["caseId"], newest["id"], "worker-2")


def test_claim_publication_failure_is_reconciled_without_losing_acceptance(claims_service):
    class Publisher:
        fails = True
        delivered = []

        def publish(self, claim_id, run_id):
            if self.fails:
                raise ConnectionError("Synthetic publication failure")
            self.delivered.append((claim_id, run_id))

    publisher = Publisher()
    service = ClaimService(replace(claims_service.settings, mode="azure"), claims_service.store, publisher)
    run = service.accept(ClaimUpdate.model_validate(update_payload()))
    with pytest.raises(ConnectionError):
        service.publish_pending()
    assert service.get(run["caseId"], run["id"]).body["publish_pending"]
    publisher.fails = False
    assert service.publish_pending() == 1
    service.receive(run["caseId"], run["id"])
    assert service.pending()[0]["id"] == run["id"]


@pytest.fixture
def claims_engine(claims_service, tmp_path):
    source, artifacts = FileBlobs(tmp_path / "evidence"), FileBlobs(tmp_path / "artifacts")
    source.put("claims/DEMO-MOTOR-001/report.txt", b"Synthetic report", "text/plain")
    with SqliteSaver.from_conn_string(str(tmp_path / "graph.sqlite3")) as saver:
        yield Engine(claims_service, EvidenceReader(claims_service.settings, source, artifacts), FixtureAssessors(), artifacts, saver)


def test_real_langgraph_pipeline_exports_a_grounded_advisory_bundle(claims_engine):
    content = b"case_type: OD Repair\nrepair_estimate: missing\nthird_party_involvement: reported\n"
    claims_engine.reader.source.put("claims/DEMO-MOTOR-001/report.txt", content, "text/plain")
    payload = update_payload()
    payload["documents"][0]["sha256"] = hashlib.sha256(content).hexdigest()
    run = claims_engine.service.accept(ClaimUpdate.model_validate(payload))
    assert claims_engine.tick() == 1
    completed = claims_engine.service.get(run["caseId"], run["id"]).body
    bundle = get_json(claims_engine.artifacts, completed["bundle_path"])
    assert completed["state"] == "completed"
    assert {item["specialist"] for item in bundle["assessments"]} == {"classification", "fraud", "recovery", "weather"}
    assert bundle["write_back_performed"] is False
    assert bundle["versions"]["model"] == "deterministic-synthetic-fixture"
    assert bundle["recommendations"][0]["evidence"][0]["start"] == content.decode().index("repair_estimate: missing")
    assert claims_engine.tick() == 0


def test_graph_recovery_does_not_repeat_completed_specialists(claims_engine):
    class FailOnce(FixtureAssessors):
        calls = []
        fails = True

        def assess(self, specialist, update, documents):
            self.calls.append(specialist)
            if specialist == "recovery" and self.fails:
                self.fails = False
                raise ConnectionError("Synthetic interrupted assessment")
            return super().assess(specialist, update, documents)

    assessors = FailOnce()
    claims_engine.assessors = assessors
    run = claims_engine.service.accept(ClaimUpdate.model_validate(update_payload()))
    assert claims_engine.tick() == 0
    assert claims_engine.service.get(run["caseId"], run["id"]).body["state"] == "failed"
    claims_engine.service.retry(run["caseId"], run["id"])
    assert claims_engine.tick() == 1
    assert assessors.calls == ["classification", "fraud", "recovery", "recovery", "weather"]


def test_tampered_evidence_fails_closed_before_any_assessment(claims_engine):
    claims_engine.reader.source.put("claims/DEMO-MOTOR-001/report.txt", b"Changed content", "text/plain")
    run = claims_engine.service.accept(ClaimUpdate.model_validate(update_payload()))
    assert claims_engine.tick() == 0
    assert claims_engine.service.get(run["caseId"], run["id"]).body["error_code"] == "evidence_integrity_mismatch"


@pytest.fixture
def claims_api(tmp_path):
    settings = replace(Settings(), data_dir=tmp_path / "data", evidence_dir=tmp_path / "source", simulator_enabled=True)
    resource = build_claim_resources(settings)
    resource.source.put("claims/DEMO-MOTOR-001/report.txt", b"Synthetic report", "text/plain")
    resource.source.put("scenarios.json", json.dumps({
        "initial": update_payload(), "updated": update_payload(2, "synthetic-update-2"),
    }).encode(), "application/json")
    with TestClient(create_app(factory=lambda: resource), client=("127.0.0.1", 12345)) as client:
        yield client, resource


def test_simulated_update_to_reviewed_bundle_and_stale_review_rejection(claims_api):
    client, resource = claims_api
    response = client.post("/simulator/events", json={"scenario": "initial"})
    assert response.status_code == 202
    run = response.json()
    assert client.post("/simulator/events", json={"scenario": "duplicate"}).json()["run_id"] == run["run_id"]
    assert len(client.get("/runs").json()["items"]) == 1
    assert resource.engine.tick() == 1
    base = f"/claims/{run['claim_id']}/runs/{run['run_id']}"
    draft = client.get(f"{base}/bundle").json()
    assert draft["bundle_revision"] == 1
    assert client.get(f"{base}/summary").status_code == 200
    review = {"event_id": "synthetic-review-1", "expected_bundle_revision": 1, "note": "Synthetic evidence reviewed", "actions": {
        action["action_id"]: {"decision": "approve", "note": "Synthetic recommendation checked"}
        for action in draft["recommendations"]
    }}
    reviewed = client.post(f"{base}/reviews", json=review)
    assert reviewed.status_code == 200
    assert reviewed.json()["bundle_revision"] == 2
    assert reviewed.json()["reviewed_by"] == "local-synthetic-reviewer"
    assert client.post(f"{base}/reviews", json=review).json() == reviewed.json()
    assert client.post(f"{base}/reviews", json={**review, "note": "Changed"}).status_code == 409
    newer = client.post("/simulator/events", json={"scenario": "updated"})
    assert newer.status_code == 202
    assert client.get(base).json()["is_current"] is False
    assert client.post(f"{base}/reviews", json={
        **review, "event_id": "synthetic-review-stale", "expected_bundle_revision": 2,
    }).status_code == 412
    original = get_json(resource.artifacts, f"bundles/{run['claim_id']}/{run['run_id']}/revision-1/bundle.json")
    assert original["status"] == "draft"


def test_missing_document_is_a_visible_limitation_not_silent_success(claims_api):
    client, resource = claims_api
    run = client.post("/simulator/events", json={"scenario": "missing_document"}).json()
    assert resource.engine.tick() == 1
    bundle = client.get(f"/claims/{run['claim_id']}/runs/{run['run_id']}/bundle").json()
    assert "missing_document:missing-report" in bundle["limitations"]
    assert all(assessment["status"] == "unavailable" for assessment in bundle["assessments"])


def test_evidence_download_checks_claim_membership_and_integrity(claims_api):
    client, resource = claims_api
    run = client.post("/simulator/events", json={"scenario": "initial"}).json()
    path = f"/claims/{run['claim_id']}/runs/{run['run_id']}/documents"
    assert client.get(f"{path}/other-document").status_code == 404
    assert client.get(f"{path}/loss-report").content == b"Synthetic report"
    resource.source.put("claims/DEMO-MOTOR-001/report.txt", b"Tampered report", "text/plain")
    assert client.get(f"{path}/loss-report").status_code == 409


def test_cloud_api_does_not_trust_caller_supplied_principal_headers(claims_api):
    client, resource = claims_api
    resource.settings = replace(resource.settings, mode="azure", tenant_id="synthetic-tenant", api_audience="claims-api")
    assert client.get("/runs", headers={"x-ms-client-principal": "forged"}).status_code == 401
    assert client.post("/claim-updates", json=update_payload()).status_code == 401


def test_function_roles_do_not_expose_each_others_endpoints(tmp_path):
    resource = build_claim_resources(replace(Settings(), data_dir=tmp_path / "data", evidence_dir=tmp_path / "source"))
    try:
        intake = create_app("intake", factory=lambda: resource)
        paths = {route.path for route in intake.routes}
        assert "/claim-updates" in paths
        assert "/runs" not in paths
        assert "/simulator/events" not in paths
        engine = create_app("engine", factory=lambda: resource)
        assert "/claim-updates" not in {route.path for route in engine.routes}
        assert "/simulator/events" not in {route.path for route in engine.routes}
    finally:
        resource.close()


def test_preloaded_simulator_catalog_has_valid_pinned_document_hashes(tmp_path):
    resource = build_claim_resources(replace(Settings(), data_dir=tmp_path))
    try:
        for name in ("initial", "updated"):
            update = scenario(resource, name)
            for document in update.documents:
                assert hashlib.sha256(resource.source.get(document.blob_name)).hexdigest() == document.sha256
            run = resource.service.accept(update)
            assert resource.engine.tick() == 1
            bundle = get_json(resource.artifacts, resource.service.get(run["caseId"], run["id"]).body["bundle_path"])
            assert bundle["recommendations"]
            assert any(fact["field"] == "policy_reference" for fact in bundle["extracted_facts"])
            if name == "updated":
                assert not any(action["title"] == "Request a repair estimate" for action in bundle["recommendations"])
    finally:
        resource.close()


def test_claims_function_package_excludes_private_data_and_fnol_entry_points(tmp_path):
    archive_path = package(tmp_path / "claims.zip")
    with ZipFile(archive_path) as archive:
        names = archive.namelist()
        assert {"function_app.py", "host.json", "requirements.txt", "common/blobs.py", "common/ocr.py", "claim_assessment/api.py"} <= set(names)
        assert not any(name.startswith("email_intake/") for name in names)
        assert not any(".env" in name or ".venv" in name or ".azure" in name or "local.settings" in name for name in names)
        assert not any("fixtures" in name or name.endswith((".sqlite3", ".eml")) for name in names)
        entry = archive.read("function_app.py").decode()
        assert "mailbox_poll" not in entry
        assert "case_lifecycle" not in entry
    subprocess.run([
        sys.executable, "-I", "-c",
        "import sys; from importlib.util import find_spec; sys.path.insert(0, sys.argv[1]); "
        "import function_app, claim_assessment.api, common.ocr; assert find_spec('email_intake') is None",
        str(archive_path),
    ], check=True, capture_output=True, text=True)


def test_completed_checkpoint_survives_restart_before_artifact_commit(claims_engine, monkeypatch):
    run = claims_engine.service.accept(ClaimUpdate.model_validate(update_payload()))
    original_finish = claims_engine.service.finish
    monkeypatch.setattr(claims_engine.service, "finish", lambda *arguments: (_ for _ in ()).throw(ConnectionError("Synthetic commit failure")))
    assert claims_engine.tick() == 0
    monkeypatch.setattr(claims_engine.service, "finish", original_finish)
    claims_engine.service.retry(run["caseId"], run["id"])
    checkpoint_path = claims_engine.service.settings.data_dir / "graph.sqlite3"
    with SqliteSaver.from_conn_string(str(checkpoint_path)) as saver:
        reopened = Engine(claims_engine.service, claims_engine.reader, FixtureAssessors(), claims_engine.artifacts, saver)
        assert reopened.tick() == 1
    assert claims_engine.service.get(run["caseId"], run["id"]).body["state"] == "completed"


def test_unsupported_model_citations_become_manual_review(claims_engine):
    class Hallucinating(FixtureAssessors):
        def compose(self, update, documents, assessments):
            return Advice(recommendations=[Recommendation(
                action_type="review_fraud", title="Unsupported assertion", rationale="This has no supplied source",
                evidence=[Citation(document_id="not-a-source", quote="Invented quotation")],
            )])

    claims_engine.assessors = Hallucinating()
    run = claims_engine.service.accept(ClaimUpdate.model_validate(update_payload()))
    assert claims_engine.tick() == 1
    bundle = get_json(claims_engine.artifacts, claims_engine.service.get(run["caseId"], run["id"]).body["bundle_path"])
    assert bundle["recommendations"][0]["action_type"] == "manual_review"
    assert "ungrounded_action:0" in bundle["limitations"]


def test_azure_scan_gate_precedes_reading_document_bytes(claims_service, tmp_path):
    class Unscanned(FileBlobs):
        def read_reference(self, reference):
            raise AssertionError("Unscanned evidence must not be downloaded")

        def scan_reference(self, reference):
            return "pending"

    reader = EvidenceReader(replace(claims_service.settings, mode="azure"), Unscanned(tmp_path / "source"), FileBlobs(tmp_path / "artifacts"))
    assert reader.read(ClaimUpdate.model_validate(update_payload()))["pending"] is True


def test_review_publication_retries_after_transaction_failure(claims_api, monkeypatch):
    client, resource = claims_api
    run = client.post("/simulator/events", json={"scenario": "initial"}).json()
    assert resource.engine.tick() == 1
    base = f"/claims/{run['claim_id']}/runs/{run['run_id']}"
    draft = client.get(f"{base}/bundle").json()
    body = {"event_id": "synthetic-recover-review", "expected_bundle_revision": 1, "note": "Reviewed", "actions": {
        item["action_id"]: {"decision": "reject", "note": "Synthetic rejection"} for item in draft["recommendations"]
    }}
    original_batch = resource.service.store.batch
    monkeypatch.setattr(resource.service.store, "batch", lambda *arguments: (_ for _ in ()).throw(Conflict("Synthetic commit conflict")))
    assert client.post(f"{base}/reviews", json=body).status_code == 409
    monkeypatch.setattr(resource.service.store, "batch", original_batch)
    assert client.post(f"{base}/reviews", json=body).status_code == 200


def test_cloud_token_signature_tenant_audience_expiry_and_role(claims_api, monkeypatch):
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    client, resource = claims_api
    tenant = "00000000-0000-0000-0000-000000000001"
    resource.settings = replace(resource.settings, mode="azure", tenant_id=tenant, api_audience="claims-api")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr("claim_assessment.auth.key_client", lambda tenant_id: SimpleNamespace(
        get_signing_key_from_jwt=lambda token: SimpleNamespace(key=key.public_key()),
    ))
    current = datetime.now(timezone.utc)
    claims = {"iss": f"https://login.microsoftonline.com/{tenant}/v2.0", "aud": "claims-api", "tid": tenant,
              "oid": "synthetic-reviewer", "iat": current, "exp": current + timedelta(minutes=5), "roles": ["Claims.Reviewer"]}
    def request(changes):
        token = jwt.encode({**claims, **changes}, key, algorithm="RS256")
        return client.get("/runs", headers={"Authorization": f"Bearer {token}"})
    assert request({}).status_code == 200
    assert request({"roles": ["Claims.Ingest"]}).status_code == 403
    assert request({"aud": "other-api"}).status_code == 401
    assert request({"tid": "another-tenant"}).status_code == 403
    assert request({"exp": current - timedelta(minutes=1)}).status_code == 401


@pytest.mark.parametrize("api_version", ["v1", "2024-10-21"])
def test_deepagents_direct_model_path_runs_without_file_or_action_tools(monkeypatch, api_version):
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from langchain_openai import AzureChatOpenAI, ChatOpenAI

    base_model = ChatOpenAI if api_version == "v1" else AzureChatOpenAI

    class OfflineAzureModel(base_model):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            request = self._get_request_payload(messages, stop=stop, **kwargs)
            assert request["max_completion_tokens"] == 7000
            assert request["reasoning_effort"] == "low"
            assert "temperature" not in request
            assert "max_tokens" not in request
            schemas = kwargs.get("response_format", {})
            payload = Assessment(specialist="classification", status="unavailable", summary="Offline schema probe").model_dump()
            if "Advice" in str(schemas):
                payload = Advice(recommendations=[Recommendation(action_type="manual_review", title="Review", rationale="Offline probe")]).model_dump()
            tools = {item.get("function", {}).get("name") for item in kwargs.get("tools", [])}
            assert not tools.intersection({"read_file", "write_file", "execute", "task", "delete", "ls", "glob", "grep", "edit_file"})
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content=json.dumps(payload)))])

    monkeypatch.setattr(f"langchain_openai.{'ChatOpenAI' if api_version == 'v1' else 'AzureChatOpenAI'}", OfflineAzureModel)
    settings = replace(Settings(), openai_endpoint="https://synthetic.openai.azure.com", openai_api_version=api_version)
    assert settings.openai_deployment == "gpt-6-luna"
    assessors = AzureAssessors(settings, SimpleNamespace())
    result = assessors.assess("classification", ClaimUpdate.model_validate(update_payload()), [
        EvidenceText(document_id="loss-report", text="Synthetic report"),
    ])
    assert result.specialist == "classification"


def test_evidence_whitespace_is_preserved_for_page_and_character_citations():
    from claim_assessment.evidence import grounded

    document = EvidenceText(document_id="report", text="  Synthetic report\n", pages=[{"page": 1, "start": 0, "end": 19}])
    citation = grounded(Citation(document_id="report", quote="Synthetic report"), [document])
    assert document.text.startswith("  ")
    assert citation.start == 2
    assert citation.page == 1


def test_claim_api_rejects_oversized_requests_before_model_validation(claims_api):
    client, resource = claims_api
    assert client.post("/claim-updates", content=b"x" * (512 * 1024 + 1)).status_code == 413


def test_partial_run_cannot_resume_with_a_changed_model_configuration(claims_engine, monkeypatch):
    original_compose = claims_engine.assessors.compose
    monkeypatch.setattr(claims_engine.assessors, "compose", lambda *arguments: (_ for _ in ()).throw(ConnectionError("Synthetic model failure")))
    run = claims_engine.service.accept(ClaimUpdate.model_validate(update_payload()))
    assert claims_engine.tick() == 0
    monkeypatch.setattr(claims_engine.assessors, "compose", original_compose)
    monkeypatch.setattr(claims_engine.assessors, "model_name", "different-model")
    claims_engine.service.retry(run["caseId"], run["id"])
    assert claims_engine.tick() == 0
    assert claims_engine.service.get(run["caseId"], run["id"]).body["error_code"] == "execution_configuration_changed"