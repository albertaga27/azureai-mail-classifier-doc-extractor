import json
import os
from typing import Literal

import httpx
from fastapi import Depends, HTTPException, Request
from pydantic import Field

from common.exceptions import Conflict

from .auth import authorize
from .models import ClaimUpdate, Model, fingerprint
from .persistence import CLAIMS_DATA


class Simulation(Model):
    scenario: Literal["initial", "duplicate", "updated", "out_of_order", "missing_document", "revision_conflict"]


def scenario(resource, name: str) -> ClaimUpdate:
    catalog = json.loads(resource.source.get("scenarios.json"))
    payload = catalog["updated" if name == "updated" else "initial"]
    if name in {"out_of_order", "revision_conflict"}:
        payload["event_id"] = f"synthetic-{name.replace('_', '-')}-1"
    if name == "revision_conflict":
        payload["snapshot"]["facts"]["description"] = "Conflicting synthetic description at the same revision"
    if name == "missing_document":
        payload["event_id"] = "synthetic-missing-document-3"
        payload["snapshot"]["revision"] = 3
        payload["evidence_revision"] = 3
        payload["documents"] = [{
            "document_id": "missing-report", "blob_name": "claims/DEMO-MOTOR-001/not-present.txt",
            "sha256": "0" * 64, "content_type": "text/plain",
        }]
    update = ClaimUpdate.model_validate(payload)
    if not update.synthetic or update.source != "simulator":
        raise ValueError("Simulator catalog requires explicitly synthetic simulator events")
    return update


def register_simulator(app, resources, role):
    def simulator_actor(request: Request, resource=Depends(resources)):
        if not resource.settings.simulator_enabled or not resource.settings.synthetic_only:
            raise HTTPException(403, "The simulator requires explicit enablement and synthetic-only mode")
        return authorize(request, resource.settings, {"Claims.Simulator"})

    @app.get("/simulator/scenarios")
    def scenarios(actor=Depends(simulator_actor)):
        return {"items": ["initial", "duplicate", "updated", "out_of_order", "missing_document", "revision_conflict"]}

    @app.get("/simulator/claims/{claim_id}")
    def claim(claim_id: str, resource=Depends(resources), actor=Depends(simulator_actor)):
        snapshot = resource.service.store.get(CLAIMS_DATA, claim_id, "simulator-snapshot")
        if snapshot:
            return snapshot.body["snapshot"]
        initial = scenario(resource, "initial")
        if initial.snapshot.claim_id != claim_id:
            raise HTTPException(404, "Synthetic claim not found")
        return initial.snapshot

    @app.post("/simulator/events", status_code=202)
    def emit(body: Simulation, resource=Depends(resources), actor=Depends(simulator_actor)):
        update = scenario(resource, body.scenario)
        if role == "all" and resource.settings.mode == "local":
            run = resource.service.accept(update)
            result = {"claim_id": run["caseId"], "run_id": run["id"], "state": run["state"]}
        else:
            endpoint = os.environ.get("CLAIMS_INTAKE_URL", "").rstrip("/")
            if not endpoint.startswith("https://"):
                raise HTTPException(503, "An HTTPS claims intake URL is required")
            audience = os.environ.get("CLAIMS_INTAKE_AUDIENCE", "")
            if not audience:
                raise HTTPException(503, "A claims intake token audience is required")
            token = resource.credential.get_token(f"{audience}/.default").token
            response = httpx.post(
                f"{endpoint}/claim-updates", json=update.model_dump(mode="json"),
                headers={"Authorization": f"Bearer {token}"}, timeout=30, follow_redirects=False,
            )
            if response.status_code != 202:
                raise HTTPException(502, "Claims intake did not accept the synthetic event")
            result = response.json()
        claim_id = update.snapshot.claim_id
        current = resource.service.store.get(CLAIMS_DATA, claim_id, "simulator-snapshot")
        if current is None or current.body["snapshot"]["revision"] < update.snapshot.revision:
            record = {"id": "simulator-snapshot", "caseId": claim_id, "kind": "simulator_snapshot",
                      "snapshot": update.snapshot.model_dump(mode="json")}
            try:
                if current:
                    resource.service.store.replace(CLAIMS_DATA, claim_id, record, current.etag)
                else:
                    resource.service.store.create(CLAIMS_DATA, claim_id, record)
            except Conflict:
                pass
        return result