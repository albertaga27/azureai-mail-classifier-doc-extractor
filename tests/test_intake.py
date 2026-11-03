from dataclasses import replace
import json

import pytest
import requests

from email_intake.graph import GraphIntake
from email_intake.intake import IncomingAttachment, parse_fixture
from email_intake.models import Manifest, digest
from email_intake.store import INTAKE_INDEX
from conftest import mime


def response(body: dict, status: int = 200) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(body).encode()
    result.url = "https://graph.microsoft.com/v1.0/test"
    if status >= 400:
        result.raise_for_status()
    return result


def graph(resources, monkeypatch, pages):
    settings = replace(
        resources.settings, mode="azure", mailbox_enabled=True, synthetic_only=False, scan_required=True,
        mailbox="claims@synthetic.invalid", cutover="2026-01-01T00:00:00Z",
    )
    client = GraphIntake(settings, None, resources.store, resources.intake)
    iterator = iter(pages)
    monkeypatch.setattr(client, "_get", lambda url: response(next(iterator)))
    monkeypatch.setattr(client, "_message", lambda message_id: replace(
        parse_fixture(mime(message_id=message_id)), source_id=message_id,
    ))
    return client


def test_delta_pages_body_only_and_duplicate_replay(resources, monkeypatch):
    pages = [
        {"value": [{"id": "old", "receivedDateTime": "2025-01-01T00:00:00Z"}],
         "@odata.nextLink": "https://graph.microsoft.com/v1.0/next"},
        {"value": [{"id": "new", "receivedDateTime": "2026-01-15T00:00:00Z"}],
         "@odata.deltaLink": "https://graph.microsoft.com/v1.0/final"},
    ]
    client = graph(resources, monkeypatch, pages)
    assert client.poll() == 1
    assert len(resources.store.scan(INTAKE_INDEX, "receipt")) == 1
    cursor = resources.store.scan(INTAKE_INDEX, "cursor")[0]
    assert cursor.body["url"].endswith("/final")
    graph(resources, monkeypatch, pages[1:]).poll()
    assert len(resources.store.scan(INTAKE_INDEX, "receipt")) == 1


def test_cursor_does_not_advance_past_failed_publication(resources, monkeypatch):
    page = {
        "value": [{"id": "new", "receivedDateTime": "2026-01-15T00:00:00Z"}],
        "@odata.deltaLink": "https://graph.microsoft.com/v1.0/final",
    }
    client = graph(resources, monkeypatch, [page])
    original = resources.queue.publish
    monkeypatch.setattr(resources.queue, "publish", lambda item: (_ for _ in ()).throw(ConnectionError("unavailable")))
    with pytest.raises(ConnectionError):
        client.poll()
    assert not resources.store.scan(INTAKE_INDEX, "cursor")
    assert resources.store.scan(INTAKE_INDEX, "receipt")
    monkeypatch.setattr(resources.queue, "publish", original)
    graph(resources, monkeypatch, [page]).poll()
    assert len(resources.store.scan(INTAKE_INDEX, "receipt")) == 1
    assert resources.store.scan(INTAKE_INDEX, "cursor")


def test_expired_cursor_is_rebootstrapped_with_persisted_checkpoint(resources, monkeypatch):
    page = {"value": [], "@odata.deltaLink": "https://graph.microsoft.com/v1.0/final"}
    client = graph(resources, monkeypatch, [page])
    client.poll()
    calls = 0

    def get(url):
        nonlocal calls
        calls += 1
        return response({}, 410) if calls == 1 else response(page)

    monkeypatch.setattr(client, "_get", get)
    assert client.poll() == 0
    assert calls == 2


def test_external_continuation_urls_are_rejected():
    with pytest.raises(ValueError, match="outside Microsoft Graph"):
        GraphIntake._validate_url("https://untrusted.invalid/steal-token")


def test_unavailable_attachments_are_explicit_not_dropped(resources):
    incoming = replace(parse_fixture(mime()), attachments=[
        IncomingAttachment("missing", "missing.pdf", "application/pdf", None, "attachment_unavailable", 123),
    ])
    key = resources.intake.preserve(incoming, "synthetic-fixtures", True)
    receipt = resources.store.get(INTAKE_INDEX, key, key)
    from email_intake.evidence import get_json

    manifest = Manifest.model_validate(get_json(resources.blobs, receipt.body["manifest_path"]))
    assert manifest.attachments[0].problem == "attachment_unavailable"
    assert manifest.attachments[0].blob_path is None


def test_scanning_pending_cannot_reach_analysis(resources, monkeypatch):
    key = resources.intake.preserve(parse_fixture(mime()), "synthetic-fixtures", True)
    case_id = resources.service.associate(key)
    context = resources.service.begin_session(case_id)
    resources.processor.settings = replace(resources.settings, scan_required=True)
    monkeypatch.setattr(resources.blobs, "scan_status", lambda path: "pending")
    assert resources.processor.read(context) == {"pending": True}
    monkeypatch.setattr(resources.blobs, "scan_status", lambda path: "No threats found")
    assert resources.processor.read(context) == {"pending": False}


def test_poison_work_is_persisted_and_replayable(resources):
    from email_intake.models import WorkItem
    from email_intake.worker import reconcile, tick

    key = resources.intake.preserve(parse_fixture(mime()), "synthetic-fixtures", True)
    poison_key = resources.service.record_poison(WorkItem(kind="receipt", key=key))
    assert resources.store.get(INTAKE_INDEX, poison_key, poison_key).body["state"] == "requires_operator"
    resources.service.replay_poison(poison_key, "reviewer")
    reconcile(resources)
    tick(resources)
    assert len(resources.service.list_cases(100, "")) == 1
