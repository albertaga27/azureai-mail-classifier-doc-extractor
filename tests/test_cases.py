from dataclasses import replace
from email.message import EmailMessage
from pathlib import Path
import uuid

import pytest

from email_intake.evidence import get_json
from email_intake.intake import parse_fixture
from email_intake.models import CaseStatus, CaseType, Decision, RetryRequest, WorkItem
from email_intake.resources import build_resources
from email_intake.store import CASE_DATA, INTAKE_INDEX, CommandError, Conflict
from email_intake.worker import reconcile, tick
from conftest import FIELDS, ingest, mime


def test_attachment_content_precedes_classification_and_document_gate(resources):
    case_id = ingest(resources)
    case, _ = resources.service.get(case_id)
    assert case.case_type == CaseType.REPAIR
    assert case.status == CaseStatus.WAITING
    assert case.fields["policy_reference"].value == FIELDS["policy_reference"]
    assert case.fields["policy_reference"].evidence[0].document_id != f"body-{case.message_keys[0]}"
    assert [issue.code for issue in case.issues] == ["documents_unconfirmed"]
    bundle = get_json(resources.blobs, case.bundle_path)
    assert bundle["registered_claim"] is False
    assert bundle["policy_match"] == "unverified"
    assert bundle["rule_version"] == "motor-demo-1"


def test_model_analysis_cache_includes_endpoint_deployment_and_reasoning(resources):
    from email_intake.models import SessionContext

    case_id = ingest(resources)
    case, _ = resources.service.get(case_id)
    context = SessionContext(case_id=case_id, session_id=case.last_session, evidence_version=case.evidence_version, manifest_paths=case.manifest_paths)
    original = resources.processor._analysis_path(context)
    assert resources.blobs.exists(original)
    for changes in (
        {"openai_endpoint": "https://different.openai.azure.com"},
        {"openai_deployment": "approved-different-deployment"},
        {"openai_reasoning_effort": "low"},
    ):
        resources.processor.settings = replace(resources.settings, **changes)
        assert resources.processor._analysis_path(context) != original
        resources.processor.analyze(context)
        assert resources.blobs.exists(resources.processor._analysis_path(context))


def test_human_confirmation_produces_versioned_handoff(resources):
    case_id = ingest(resources)
    before, _ = resources.service.get(case_id)
    request = Decision(
        event_id=str(uuid.uuid4()), expected_version=before.version,
        documents_sufficient=True, note="Synthetic evidence checked",
    )
    resources.service.decision(case_id, request, "reviewer-1")
    tick(resources)
    after, _ = resources.service.get(case_id)
    assert after.status == CaseStatus.READY
    assert after.bundle_path != before.bundle_path
    assert get_json(resources.blobs, before.bundle_path)["status"] == "waiting_for_information"
    assert resources.service.events(case_id)[-1]["state"] in {"applied"}


def test_duplicate_mail_and_queue_delivery_do_not_create_cases(resources):
    raw = mime()
    case_id = ingest(resources, raw)
    original, _ = resources.service.get(case_id)
    ingest(resources, raw)
    resources.queue.publish(WorkItem(kind="case", key=case_id))
    tick(resources)
    after, _ = resources.service.get(case_id)
    assert len(resources.service.list_cases(100, "")) == 1
    assert after.message_keys == original.message_keys
    assert after.version == original.version
    assert len(resources.service.events(case_id)) == 1


def test_body_only_reply_reuses_case_and_retains_conflicts(resources):
    case_id = ingest(resources)
    key = resources.intake.preserve(parse_fixture(mime(
        "reply", reply_to="first", fields={"policy_reference": "DIFFERENT-POLICY"}, attachment=False,
    )), "synthetic-fixtures", True)
    tick(resources)
    receipt = resources.store.get(INTAKE_INDEX, key, key)
    case, _ = resources.service.get(case_id)
    assert receipt.body["case_id"] == case_id
    assert case.evidence_version == 2
    assert case.status == CaseStatus.REVIEW
    assert any(issue.code == "conflicting_values" for issue in case.issues)
    assert len(case.fields["policy_reference"].candidates) == 2


def test_stale_decision_and_reused_event_are_explicit(resources):
    case_id = ingest(resources)
    case, _ = resources.service.get(case_id)
    request = Decision(event_id=str(uuid.uuid4()), expected_version=case.version, documents_sufficient=True, note="Reviewed")
    resources.service.decision(case_id, request, "reviewer")
    tick(resources)
    resources.service.decision(case_id, request, "reviewer")
    with pytest.raises(CommandError, match="different content"):
        resources.service.decision(case_id, request.model_copy(update={"note": "Different"}), "reviewer")
    with pytest.raises(CommandError) as error:
        resources.service.decision(case_id, request.model_copy(update={"event_id": str(uuid.uuid4())}), "reviewer")
    assert error.value.status == 412


def test_same_name_attachments_keep_distinct_identities(resources):
    message = EmailMessage()
    message["From"], message["To"] = "driver@synthetic.invalid", "claims@synthetic.invalid"
    message["Date"], message["Message-ID"] = "Thu, 15 Jan 2026 12:00:00 +0000", "<two@synthetic.invalid>"
    message.set_content("Synthetic files")
    for text in (b"policy_reference: ONE", b"policy_reference: TWO"):
        message.add_attachment(text, maintype="text", subtype="plain", filename="same.txt")
    case_id = ingest(resources, message.as_bytes())
    case, _ = resources.service.get(case_id)
    manifest = get_json(resources.blobs, case.manifest_paths[0])
    attachments = manifest["attachments"]
    assert len({item["document_id"] for item in attachments}) == 2
    assert len({item["blob_path"] for item in attachments}) == 2


def test_queue_publish_failure_is_recoverable_from_receipt(resources, monkeypatch):
    original = resources.queue.publish
    monkeypatch.setattr(resources.queue, "publish", lambda item: (_ for _ in ()).throw(ConnectionError("queue unavailable")))
    with pytest.raises(ConnectionError):
        resources.intake.preserve(parse_fixture(mime()), "synthetic-fixtures", True)
    receipts = resources.store.scan(INTAKE_INDEX, "receipt")
    assert len(receipts) == 1 and receipts[0].body["dispatch_pending"]
    monkeypatch.setattr(resources.queue, "publish", original)
    reconcile(resources)
    tick(resources)
    assert len(resources.service.list_cases(100, "")) == 1


def test_restart_after_begin_recovers_same_session(resources):
    key = resources.intake.preserve(parse_fixture(mime()), "synthetic-fixtures", True)
    case_id = resources.service.associate(key)
    context = resources.service.begin_session(case_id)
    reopened = build_resources(resources.settings)
    assert reopened.service.begin_session(case_id) == context
    reopened.processor.read(context)
    reopened.processor.analyze(context)
    reopened.processor.finish(context)
    reopened.processor.finish(context)
    assert reopened.service.get(case_id)[0].status == CaseStatus.WAITING


def test_new_evidence_during_processing_is_not_lost(resources):
    key = resources.intake.preserve(parse_fixture(mime()), "synthetic-fixtures", True)
    case_id = resources.service.associate(key)
    context = resources.service.begin_session(case_id)
    reply = resources.intake.preserve(parse_fixture(mime("reply", "first", attachment=False)), "synthetic-fixtures", True)
    assert resources.service.associate(reply) == case_id
    resources.processor.read(context)
    resources.processor.analyze(context)
    resources.processor.finish(context)
    assert resources.service.get(case_id)[0].pending_events == 1
    tick(resources)
    assert resources.service.get(case_id)[0].evidence_version == 2


def test_conditional_writes_prevent_lost_updates(resources):
    case_id = ingest(resources)
    record = resources.store.get(CASE_DATA, case_id, case_id)
    resources.store.replace(CASE_DATA, case_id, record.body, record.etag)
    with pytest.raises(Conflict):
        resources.store.replace(CASE_DATA, case_id, record.body, record.etag)
    assert resources.service.claim_dispatch(case_id, "first")
    assert not resources.service.claim_dispatch(case_id, "second")


def test_missing_fields_and_unknown_type_remain_actionable(resources):
    case_id = ingest(resources, mime(fields={}, case_type="Travel"))
    case, _ = resources.service.get(case_id)
    assert case.status == CaseStatus.REVIEW
    assert case.case_type == CaseType.UNKNOWN
    assert sum(issue.code == "missing_field" for issue in case.issues) == 5


def test_handler_corrections_resolve_missing_fields(resources):
    fields = {name: value for name, value in FIELDS.items() if name != "claimant_name"}
    case_id = ingest(resources, mime(fields=fields))
    case, _ = resources.service.get(case_id)
    resources.service.decision(case_id, Decision(
        event_id=str(uuid.uuid4()), expected_version=case.version,
        corrections={"claimant_name": "Human Confirmed Driver"},
        documents_sufficient=True, note="Checked synthetic source with handler",
    ), "reviewer")
    tick(resources)
    case, _ = resources.service.get(case_id)
    assert case.status == CaseStatus.READY
    assert case.fields["claimant_name"].confirmed_by == "reviewer"


def test_technical_failure_and_explicit_retry(resources):
    case_id = ingest(resources)
    resources.service.fail_session(case_id, "synthetic_failure")
    case, _ = resources.service.get(case_id)
    assert case.status == CaseStatus.FAILED
    resources.service.retry(case_id, RetryRequest(
        event_id=str(uuid.uuid4()), expected_version=case.version, note="Retry after simulated recovery",
    ), "reviewer")
    tick(resources)
    assert resources.service.get(case_id)[0].status == CaseStatus.WAITING
