from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from common.exceptions import CommandError, Conflict, NotFound
from common.store import Record, Store, Write

from .config import Settings
from .models import ClaimUpdate, RetryCommand, fingerprint, now
from .persistence import CLAIMS_DATA


class Publisher(Protocol):
    def publish(self, claim_id: str, run_id: str) -> None: ...


class ClaimService:
    def __init__(self, settings: Settings, store: Store, publisher: Publisher | None = None):
        self.settings, self.store, self.publisher = settings, store, publisher

    def get(self, claim_id: str, item_id: str) -> Record:
        record = self.store.get(CLAIMS_DATA, claim_id, item_id)
        if record is None:
            raise NotFound("Claim or assessment run not found")
        return record

    def runs(self, claim_id: str | None = None, after: str = "", limit: int = 50) -> list[dict[str, Any]]:
        filters = {"caseId": claim_id} if claim_id else {}
        return [record.body for record in self.store.scan(CLAIMS_DATA, "claim_run", filters, limit, after)]

    def accept(self, update: ClaimUpdate) -> dict[str, Any]:
        if self.settings.synthetic_only and not update.synthetic:
            raise CommandError("synthetic_required", "Only explicitly synthetic claim updates are enabled", 403)
        claim_id, run_id = update.snapshot.claim_id, update.run_id
        event_key = "event-" + fingerprint([update.source, update.event_id])[:40]
        payload = update.model_dump(mode="json")
        hashed = fingerprint(payload)
        for _ in range(5):
            event = self.store.get(CLAIMS_DATA, claim_id, event_key)
            if event:
                if event.body["payload_hash"] != hashed:
                    raise CommandError("event_id_reused", "Event ID was reused with different content")
                return self.get(claim_id, event.body["run_id"]).body
            existing = self.store.get(CLAIMS_DATA, claim_id, run_id)
            if existing and existing.body["business_hash"] != update.business_hash:
                raise CommandError("revision_conflict", "This claim/evidence revision already has different content")
            head = self.store.get(CLAIMS_DATA, claim_id, "claim")
            version = [update.snapshot.revision, update.evidence_revision]
            latest = head is None or tuple(version) > tuple(head.body["source_version"])
            writes = [Write({
                "id": event_key, "caseId": claim_id, "kind": "claim_event", "run_id": run_id,
                "payload_hash": hashed, "accepted_at": now(),
            })]
            run = existing.body if existing else {
                "id": run_id, "caseId": claim_id, "kind": "claim_run", "event": payload,
                "business_hash": update.business_hash, "created_at": now(),
                "state": "accepted" if latest else "superseded", "attempts": 0,
                "ready": self.settings.mode == "local", "publish_pending": self.settings.mode == "azure" and latest,
                "bundle_revision": 0, "bundle_path": None, "error_code": None,
            }
            if not existing:
                writes.append(Write(run))
            if latest:
                writes.append(Write({
                    **(head.body if head else {}), "id": "claim", "caseId": claim_id, "kind": "claim_head",
                    "source_version": version, "latest_run_id": run_id, "updated_at": now(),
                }, head.etag if head else None))
            try:
                self.store.batch(claim_id, writes)
                return run
            except Conflict:
                continue
        raise Conflict("Claim acceptance is busy; retry the identical event")

    def publish_pending(self, limit: int = 100) -> int:
        if self.publisher is None:
            return 0
        published = 0
        for record in self.store.scan(CLAIMS_DATA, "claim_run", {"publish_pending": True}, limit):
            self.publisher.publish(record.body["caseId"], record.body["id"])
            try:
                self.store.replace(CLAIMS_DATA, record.body["caseId"], {
                    **record.body, "publish_pending": False,
                }, record.etag)
            except Conflict:
                continue
            published += 1
        return published

    def receive(self, claim_id: str, run_id: str) -> None:
        record = self.get(claim_id, run_id)
        if not record.body["ready"]:
            self.store.replace(CLAIMS_DATA, claim_id, {**record.body, "ready": True}, record.etag)

    def pending(self) -> list[dict[str, Any]]:
        result = []
        for state in ("accepted", "processing"):
            result.extend(record.body for record in self.store.scan(
                CLAIMS_DATA, "claim_run", {"state": state, "ready": True}, 100,
            ))
        return sorted(result, key=lambda run: run["created_at"])

    def acquire(self, claim_id: str, run_id: str, owner: str) -> bool:
        head = self.get(claim_id, "claim")
        run = self.get(claim_id, run_id)
        if run.body["state"] not in {"accepted", "processing"}:
            return False
        lease = self.store.get(CLAIMS_DATA, claim_id, "engine-lease")
        current = datetime.now(timezone.utc)
        if lease and datetime.fromisoformat(lease.body["until"]) > current:
            return False
        if head.body["latest_run_id"] != run_id:
            self.store.replace(CLAIMS_DATA, claim_id, {**run.body, "state": "superseded"}, run.etag)
            return False
        try:
            self.store.batch(claim_id, [
                Write({**head.body}, head.etag),
                Write({"id": "engine-lease", "caseId": claim_id, "kind": "claim_lease", "owner": owner,
                       "until": (current + timedelta(seconds=self.settings.lease_seconds)).isoformat()},
                      lease.etag if lease else None),
                Write({**run.body, "state": "processing", "attempts": run.body["attempts"] + 1}, run.etag),
            ])
            return True
        except Conflict:
            return False

    def renew(self, claim_id: str, owner: str) -> None:
        lease = self.get(claim_id, "engine-lease")
        if lease.body["owner"] != owner or datetime.fromisoformat(lease.body["until"]) <= datetime.now(timezone.utc):
            raise Conflict("Assessment ownership expired")
        self.store.replace(CLAIMS_DATA, claim_id, {
            **lease.body, "until": (datetime.now(timezone.utc) + timedelta(seconds=self.settings.lease_seconds)).isoformat(),
        }, lease.etag)

    def finish(self, claim_id: str, run_id: str, owner: str, bundle_path: str) -> None:
        head, run, lease = self.get(claim_id, "claim"), self.get(claim_id, run_id), self.get(claim_id, "engine-lease")
        if lease.body["owner"] != owner or datetime.fromisoformat(lease.body["until"]) <= datetime.now(timezone.utc):
            raise Conflict("Assessment ownership expired")
        self.store.batch(claim_id, [
            Write({**head.body}, head.etag),
            Write({**run.body, "state": "completed" if head.body["latest_run_id"] == run_id else "superseded",
                   "bundle_revision": 1, "bundle_path": bundle_path, "error_code": None}, run.etag),
            Write({**lease.body, "until": now()}, lease.etag),
        ])

    def fail(self, claim_id: str, run_id: str, owner: str, code: str) -> None:
        run, lease = self.get(claim_id, run_id), self.get(claim_id, "engine-lease")
        if lease.body["owner"] != owner:
            return
        self.store.batch(claim_id, [
            Write({**run.body, "state": "failed", "error_code": code}, run.etag),
            Write({**lease.body, "until": now()}, lease.etag),
        ])

    def retry(self, claim_id: str, run_id: str, command: RetryCommand | None = None, actor: str = "system") -> dict[str, Any]:
        head, run = self.get(claim_id, "claim"), self.get(claim_id, run_id)
        command_id = "retry-" + fingerprint([command.event_id])[:40] if command else None
        hashed = fingerprint({"request": command.model_dump(), "actor": actor, "run_id": run_id}) if command else None
        previous = self.store.get(CLAIMS_DATA, claim_id, command_id) if command_id else None
        if previous:
            if previous.body["payload_hash"] != hashed:
                raise CommandError("retry_id_reused", "Retry event ID was reused with different content")
            return run.body
        if head.body["latest_run_id"] != run_id:
            raise CommandError("superseded_run", "A newer revision must be assessed", 412)
        if run.body["state"] != "failed":
            raise CommandError("retry_not_required", "Only failed runs can be retried")
        body = {**run.body, "state": "accepted", "error_code": None}
        writes = [Write({**head.body}, head.etag), Write(body, run.etag)]
        if command:
            writes.append(Write({
                "id": command_id, "caseId": claim_id, "kind": "claim_retry", "run_id": run_id,
                "payload_hash": hashed, "actor": actor, "note": command.note, "requested_at": now(),
            }))
        self.store.batch(claim_id, writes)
        return body