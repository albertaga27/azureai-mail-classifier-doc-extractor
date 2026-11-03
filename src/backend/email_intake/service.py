import re
import uuid
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Any

from .config import Settings
from .evidence import Blobs, get_json, put_json
from .models import (
    PROCESSOR_VERSION, RULE_VERSION, Attachment, Case, CaseStatus, CaseType, Correction, Decision, Manifest,
    RetryRequest, SessionContext, WorkItem, digest, payload_hash, utcnow,
)
from .queue import WorkQueue
from .store import CASE_DATA, INTAKE_INDEX, CommandError, Conflict, NotFound, Record, Store, Write


class CaseService:
    def __init__(self, settings: Settings, store: Store, blobs: Blobs, queue: WorkQueue):
        self.settings, self.store, self.blobs, self.queue = settings, store, blobs, queue

    def get(self, case_id: str) -> tuple[Case, str]:
        record = self.store.get(CASE_DATA, case_id, case_id)
        if record is None:
            raise NotFound("Case not found")
        return Case.model_validate(record.body), record.etag

    def list_cases(self, limit: int, after: str, status: str | None = None) -> list[Case]:
        filters = {"status": status} if status else {}
        return [Case.model_validate(record.body) for record in self.store.scan(CASE_DATA, "case", filters, limit, after)]

    def events(self, case_id: str, after: str = "", limit: int = 100) -> list[dict[str, Any]]:
        self.get(case_id)
        return [record.body for record in self.store.scan(CASE_DATA, "event", {"caseId": case_id}, limit, after)]

    def _case_for(self, manifest: Manifest) -> tuple[str, str | None]:
        candidates: set[str] = set()
        references = [manifest.internet_message_id, *manifest.reply_to]
        for reference in filter(None, references):
            key = digest("message-reference", manifest.mailbox_key, reference)
            record = self.store.get(INTAKE_INDEX, key, key)
            if record:
                candidates.add(record.body["case_id"])
        explicit = re.findall(r"\bcase-[a-f0-9]{32}\b", manifest.subject)
        for case_id in explicit:
            if self.store.get(CASE_DATA, case_id, case_id):
                candidates.add(case_id)
        if len(candidates) == 1:
            candidate = next(iter(candidates))
            case, _ = self.get(candidate)
            if case.manifest_paths:
                first = Manifest.model_validate(get_json(self.blobs, case.manifest_paths[0]))
                if parseaddr(first.sender)[1].casefold() != parseaddr(manifest.sender)[1].casefold():
                    return f"case-{digest(manifest.message_key)[:32]}", "Sender changed on a referenced case; handler association required"
            return candidate, None
        issue = (
            "Reply references multiple cases; handler association required" if len(candidates) > 1
            else "Reply could not be associated with a known case" if manifest.reply_to or explicit else None
        )
        return f"case-{digest(manifest.message_key)[:32]}", issue

    def associate(self, receipt_key: str) -> str:
        receipt = self.store.get(INTAKE_INDEX, receipt_key, receipt_key)
        if receipt is None:
            raise NotFound("Intake receipt not found")
        manifest = Manifest.model_validate(get_json(self.blobs, receipt.body["manifest_path"]))
        case_id = receipt.body["case_id"]
        if not case_id:
            case_id, issue = self._case_for(manifest)
            changed = {**receipt.body, "case_id": case_id, "correlation_issue": issue}
            self.store.replace(INTAKE_INDEX, receipt_key, changed, receipt.etag)
            receipt = self.store.get(INTAKE_INDEX, receipt_key, receipt_key)
            if receipt is None:
                raise NotFound("Intake receipt disappeared")
        case_id = str(case_id)
        case = Case(id=case_id, caseId=case_id, correlation_issue=receipt.body.get("correlation_issue"))
        try:
            self.store.create(CASE_DATA, case_id, case.model_dump(mode="json"))
        except Conflict:
            self.get(case_id)
        self._accept(
            case_id, f"mail-{manifest.message_key}", "mail",
            {"message_key": manifest.message_key, "manifest_path": receipt.body["manifest_path"]}, "intake", None,
        )
        if manifest.internet_message_id:
            reference_key = digest("message-reference", manifest.mailbox_key, manifest.internet_message_id)
            reference = {"id": reference_key, "key": reference_key, "kind": "reference", "case_id": case_id}
            try:
                self.store.create(INTAKE_INDEX, reference_key, reference)
            except Conflict:
                existing = self.store.get(INTAKE_INDEX, reference_key, reference_key)
                if existing is None or existing.body["case_id"] != case_id:
                    raise CommandError("ambiguous_message_id", "Message identifier is already associated with another case")
        latest = self.store.get(INTAKE_INDEX, receipt_key, receipt_key)
        if latest and latest.body["dispatch_pending"]:
            self.store.replace(INTAKE_INDEX, receipt_key, {**latest.body, "dispatch_pending": False}, latest.etag)
        return case_id

    def _accept(
        self, case_id: str, event_id: str, event_type: str, payload: dict[str, Any],
        actor: str, expected_version: int | None, allow_busy: bool = False,
    ) -> dict[str, Any]:
        item_id = f"evt-{event_id}"
        hashed = payload_hash({"type": event_type, "payload": payload, "actor": actor})
        existing = self.store.get(CASE_DATA, case_id, item_id)
        if existing:
            if existing.body["payload_hash"] != hashed:
                raise CommandError("event_id_reused", "This event ID was already used with different content")
            self.queue.publish(WorkItem(kind="case", key=case_id))
            return existing.body
        case, etag = self.get(case_id)
        if expected_version is not None and case.version != expected_version:
            raise CommandError("stale_case_version", "Reload the case before submitting a decision", 412)
        if expected_version is not None and not allow_busy and (case.active_session or case.pending_events):
            raise CommandError("case_busy", "Wait for current processing before submitting a handler command")
        if case.pending_events >= 100:
            raise CommandError("case_inbox_full", "Case work must drain before more events can be accepted", 503)
        case.version += 1
        case.pending_events += 1
        case.needs_dispatch = True
        case.updated_at = utcnow()
        case.restart_requested = True
        case.status = CaseStatus.RECEIVED if not case.active_session else CaseStatus.PROCESSING
        case.bundle_path = None
        event = {
            "id": item_id, "caseId": case_id, "kind": "event", "event_type": event_type,
            "state": "pending", "sequence": case.version, "actor": actor,
            "basis_evidence_version": case.evidence_version, "payload": payload, "payload_hash": hashed,
            "accepted_at": utcnow(),
        }
        self.store.batch(case_id, [Write(case.model_dump(mode="json"), etag), Write(event)])
        self.queue.publish(WorkItem(kind="case", key=case_id))
        return event

    def decision(self, case_id: str, decision: Decision, actor: str) -> dict[str, Any]:
        if not decision.note.strip():
            raise CommandError("decision_reason_required", "A non-blank review reason is required", 422)
        if decision.case_type == CaseType.UNKNOWN:
            raise CommandError("unsupported_case_type", "A handler confirmation must select OD Repair or OD Theft", 422)
        if any(not value.strip() or len(value) > 4000 for value in decision.corrections.values()):
            raise CommandError("invalid_correction", "Field corrections must contain 1-4000 characters", 422)
        return self._accept(
            case_id, decision.event_id, "decision", decision.model_dump(mode="json"), actor, decision.expected_version,
        )

    def retry(self, case_id: str, request: RetryRequest, actor: str) -> dict[str, Any]:
        if not request.note.strip():
            raise CommandError("retry_reason_required", "A non-blank retry reason is required", 422)
        return self._accept(
            case_id, request.event_id, "retry", request.model_dump(mode="json"), actor,
            request.expected_version, allow_busy=True,
        )

    def begin_session(self, case_id: str) -> SessionContext | None:
        case, etag = self.get(case_id)
        if case.active_session:
            session = self.store.get(CASE_DATA, case_id, case.active_session)
            if session is None:
                raise NotFound("Active session record not found")
            return SessionContext.model_validate(session.body["context"])
        events = sorted(
            self.store.scan(CASE_DATA, "event", {"caseId": case_id, "state": "pending"}, 200),
            key=lambda record: record.body["sequence"],
        )[:20]
        if not events:
            return None
        writes: list[Write] = []
        for record in events:
            event = record.body
            state = "applied"
            if event["event_type"] == "mail":
                key = event["payload"]["message_key"]
                if key not in case.message_keys:
                    if len(case.message_keys) >= self.settings.max_messages:
                        case.correlation_issue = "Case message limit reached; preserved excess evidence needs manual handling"
                        state = "requires_manual_handling"
                    else:
                        case.message_keys.append(key)
                        case.manifest_paths.append(event["payload"]["manifest_path"])
                        case.evidence_version += 1
            elif event["event_type"] == "decision":
                if event["basis_evidence_version"] != case.evidence_version:
                    state = "rejected_stale_evidence"
                else:
                    decision = Decision.model_validate(event["payload"])
                    for name, value in decision.corrections.items():
                        case.corrections[name] = Correction(
                            value=value.strip(), actor=event["actor"], note=decision.note,
                            evidence_version=case.evidence_version,
                        )
                    if decision.case_type is not None:
                        case.manual_case_type = decision.case_type
                        case.classification_confirmed_revision = case.evidence_version
                        case.classification_confirmed_by = event["actor"]
                    if decision.documents_sufficient is not None:
                        case.documents_confirmed_revision = case.evidence_version if decision.documents_sufficient else None
                        case.documents_confirmed_by = event["actor"] if decision.documents_sufficient else None
                    if decision.policy_match_confirmed is not None:
                        case.policy_confirmed_by = event["actor"] if decision.policy_match_confirmed else None
                        case.policy_confirmed_revision = case.evidence_version if decision.policy_match_confirmed else None
                    if decision.assigned_to is not None:
                        case.assigned_to = decision.assigned_to
            writes.append(Write({**event, "state": state, "applied_at": utcnow()}, record.etag))
        case.pending_events -= len(events)
        case.needs_dispatch = case.pending_events > 0
        case.version += 1
        case.status = CaseStatus.PROCESSING
        case.bundle_path = None
        case.updated_at = utcnow()
        session_id = f"session-{digest(*(record.body['id'] for record in events), PROCESSOR_VERSION, RULE_VERSION)[:32]}"
        context = SessionContext(
            case_id=case_id, session_id=session_id, evidence_version=case.evidence_version,
            manifest_paths=case.manifest_paths,
        )
        case.active_session = session_id
        session = {
            "id": session_id, "caseId": case_id, "kind": "session", "state": "processing",
            "context": context.model_dump(), "started_at": utcnow(), "event_ids": [record.body["id"] for record in events],
            "processor_version": PROCESSOR_VERSION, "rule_version": RULE_VERSION,
        }
        writes.extend([Write(case.model_dump(mode="json"), etag), Write(session)])
        self.store.batch(case_id, writes)
        return context

    def finish(self, context: SessionContext, updates: dict[str, Any], bundle: dict[str, Any]) -> None:
        case, etag = self.get(context.case_id)
        if case.active_session != context.session_id:
            if case.last_session == context.session_id:
                return
            raise Conflict("Session is no longer the active owner")
        session = self.store.get(CASE_DATA, context.case_id, context.session_id)
        if session is None:
            raise NotFound("Session not found")
        bundle_path = f"derived/{context.case_id}/{context.session_id}/handoff.json"
        put_json(self.blobs, bundle_path, bundle, immutable=True)
        updated = Case.model_validate({
            **case.model_dump(mode="json"), **updates, "bundle_path": bundle_path,
            "active_session": None, "last_session": context.session_id,
            "version": case.version + 1, "updated_at": utcnow(),
        })
        self.store.batch(context.case_id, [
            Write(updated.model_dump(mode="json"), etag),
            Write({**session.body, "state": "completed", "bundle_path": bundle_path, "completed_at": utcnow()}, session.etag),
            Write({
                "id": f"audit-{context.session_id}", "caseId": context.case_id, "kind": "audit",
                "action": "session_completed", "status": updated.status.value, "at": utcnow(),
            }),
        ])

    def fail_session(self, case_id: str, code: str) -> None:
        case, etag = self.get(case_id)
        writes = []
        if case.active_session:
            session = self.store.get(CASE_DATA, case_id, case.active_session)
            if session:
                writes.append(Write({**session.body, "state": "failed_technical", "error_code": code}, session.etag))
            case.last_session, case.active_session = case.active_session, None
        case.status = CaseStatus.FAILED
        case.bundle_path = None
        case.version += 1
        case.updated_at = utcnow()
        writes.append(Write(case.model_dump(mode="json"), etag))
        writes.append(Write({
            "id": f"audit-{uuid.uuid4().hex}", "caseId": case_id, "kind": "audit",
            "action": "technical_failure", "error_code": code, "at": utcnow(),
        }))
        self.store.batch(case_id, writes)

    def pending_cases(self) -> list[str]:
        result = []
        after = ""
        while True:
            records = self.store.scan(CASE_DATA, "case", {"needs_dispatch": True}, after=after)
            result.extend(record.body["id"] for record in records)
            if len(records) < 100:
                return result
            after = records[-1].body["id"]

    def claim_dispatch(self, case_id: str, owner: str) -> bool:
        current = self.store.get(CASE_DATA, case_id, "dispatch-lease")
        now = datetime.now(timezone.utc)
        if current and datetime.fromisoformat(current.body["until"]) > now:
            return False
        lease = {
            "id": "dispatch-lease", "caseId": case_id, "kind": "dispatch_lease",
            "owner": owner, "until": (now + timedelta(seconds=60)).isoformat(),
        }
        try:
            if current:
                self.store.replace(CASE_DATA, case_id, lease, current.etag)
            else:
                self.store.create(CASE_DATA, case_id, lease)
        except Conflict:
            return False
        return True

    def release_dispatch(self, case_id: str, owner: str) -> None:
        current = self.store.get(CASE_DATA, case_id, "dispatch-lease")
        if current and current.body["owner"] == owner:
            self.store.replace(CASE_DATA, case_id, {**current.body, "until": utcnow()}, current.etag)

    def restart_generation(self, case_id: str) -> int:
        case, etag = self.get(case_id)
        if not case.restart_requested:
            raise CommandError("runtime_stopped", "A handler retry or new evidence is required")
        case.generation += 1
        case.restart_requested = False
        self.store.replace(CASE_DATA, case_id, case.model_dump(mode="json"), etag)
        return case.generation

    def document(self, case_id: str, document_id: str) -> tuple[Attachment, bytes]:
        case, _ = self.get(case_id)
        for path in case.manifest_paths:
            manifest = Manifest.model_validate(get_json(self.blobs, path))
            for document in manifest.attachments:
                if document.document_id == document_id and document.blob_path:
                    if self.settings.scan_required and self.blobs.scan_status(document.blob_path) != "No threats found":
                        raise CommandError("document_not_clean", "Evidence is not available until scanning reports it clean", 423)
                    return document, self.blobs.get(document.blob_path)
        raise NotFound("Document is not linked to this case")

    def original(self, case_id: str, message_key: str) -> bytes:
        case, _ = self.get(case_id)
        for path in case.manifest_paths:
            manifest = Manifest.model_validate(get_json(self.blobs, path))
            if manifest.message_key == message_key:
                if self.settings.scan_required and self.blobs.scan_status(manifest.original_path) != "No threats found":
                    raise CommandError("message_not_clean", "Message scanning must report a clean verdict", 423)
                return self.blobs.get(manifest.original_path)
        raise NotFound("Message is not linked to this case")

    def record_poison(self, item: WorkItem) -> str:
        key = digest("poison", item.kind, item.key)
        record = {
            "id": key, "key": key, "kind": "poison", "work": item.model_dump(),
            "state": "requires_operator", "recorded_at": utcnow(),
        }
        try:
            self.store.create(INTAKE_INDEX, key, record)
        except Conflict:
            current = self.store.get(INTAKE_INDEX, key, key)
            if current is None:
                raise
            self.store.replace(INTAKE_INDEX, key, {
                **current.body, "state": "requires_operator", "recorded_at": utcnow(),
            }, current.etag)
        return key

    def replay_poison(self, key: str, actor: str) -> None:
        current = self.store.get(INTAKE_INDEX, key, key)
        if current is None or current.body["kind"] != "poison":
            raise NotFound("Poison work record not found")
        self.store.replace(INTAKE_INDEX, key, {
            **current.body, "state": "replay_pending", "requested_by": actor, "requested_at": utcnow(),
        }, current.etag)
        self.queue.publish(WorkItem.model_validate(current.body["work"]))
