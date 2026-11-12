from common.blobs import Blobs, get_json, put_json
from common.exceptions import CommandError
from common.store import Write

from .engine import summary
from .models import Bundle, ReviewRequest, fingerprint, now
from .persistence import CLAIMS_DATA
from .service import ClaimService


class BundleService:
    def __init__(self, service: ClaimService, artifacts: Blobs):
        self.service, self.artifacts = service, artifacts

    def get(self, claim_id: str, run_id: str) -> Bundle:
        run = self.service.get(claim_id, run_id).body
        if not run["bundle_path"]:
            raise CommandError("bundle_unavailable", "The assessment has not produced a bundle", 409)
        return Bundle.model_validate(get_json(self.artifacts, run["bundle_path"]))

    def review(self, claim_id: str, run_id: str, request: ReviewRequest, actor: str) -> Bundle:
        run = self.service.get(claim_id, run_id)
        head = self.service.get(claim_id, "claim")
        command_id = "review-" + fingerprint([request.event_id])[:40]
        hashed = fingerprint({"request": request.model_dump(mode="json"), "actor": actor, "run_id": run_id})
        previous = self.service.store.get(CLAIMS_DATA, claim_id, command_id)
        if previous:
            if previous.body["payload_hash"] != hashed:
                raise CommandError("review_id_reused", "Review event ID was reused with different content")
            return Bundle.model_validate(get_json(self.artifacts, previous.body["bundle_path"]))
        if head.body["latest_run_id"] != run_id or run.body["state"] != "completed":
            raise CommandError("stale_assessment", "A newer or incomplete assessment cannot be approved", 412)
        if run.body["bundle_revision"] != request.expected_bundle_revision:
            raise CommandError("stale_bundle", "Reload the bundle before reviewing", 412)
        bundle = self.get(claim_id, run_id)
        if set(request.actions) != {action.action_id for action in bundle.recommendations}:
            raise CommandError("incomplete_review", "Review each recommendation using its current action ID", 422)
        bundle.bundle_revision += 1
        bundle.status, bundle.reviewed_by, bundle.review_note = "reviewed", actor, request.note
        bundle.reviewed_at = now()
        bundle.reviews = request.actions
        for action in bundle.recommendations:
            review = request.actions[action.action_id]
            if review.decision == "edit":
                action.title = review.edited_title or action.title
                action.rationale = review.edited_rationale or action.rationale
        prefix = f"bundles/{claim_id}/{run_id}/reviews/{hashed}"
        path = f"{prefix}/bundle.json"
        if self.artifacts.exists(path):
            bundle = Bundle.model_validate(get_json(self.artifacts, path))
        put_json(self.artifacts, path, bundle.model_dump(mode="json"), immutable=True)
        self.artifacts.put(f"{prefix}/summary.md", summary(bundle).encode(), "text/markdown", immutable=True)
        self.service.store.batch(claim_id, [
            Write({**head.body}, head.etag),
            Write({**run.body, "bundle_revision": bundle.bundle_revision, "bundle_path": path}, run.etag),
            Write({"id": command_id, "caseId": claim_id, "kind": "claim_review", "payload_hash": hashed,
                   "run_id": run_id, "bundle_path": path, "actor": actor,
                   "bundle_revision": bundle.bundle_revision, "reviewed_at": bundle.reviewed_at}),
        ])
        return bundle