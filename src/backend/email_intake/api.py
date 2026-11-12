import base64
import binascii
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field

from common.azure import is_azure_hosted

from .intake import parse_fixture
from .models import CaseStatus, Decision, Model, RetryRequest
from .resources import Resources, get_resources
from .store import CommandError, Conflict, NotFound


log = logging.getLogger(__name__)


class FixtureRequest(Model):
    raw_mime_base64: str = Field(min_length=1, max_length=42_000_000)
    synthetic: bool


def actor(request: Request, resources: Resources) -> str:
    if resources.settings.mode == "local":
        if is_azure_hosted():
            raise HTTPException(403, "Local fixture mode is not permitted in Azure")
        if resources.settings.local_durable:
            supplied = request.headers.get("authorization", "")
            expected = resources.settings.local_api_token
            if len(expected) >= 32 and secrets.compare_digest(supplied, f"Bearer {expected}"):
                return "local-synthetic-reviewer"
            raise HTTPException(401, "A local Durable test bearer token is required")
        if not request.client or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(403, "Local fixture mode accepts loopback requests only")
        return "local-synthetic-reviewer"
    if os.environ.get("WEBSITE_AUTH_ENABLED", "").lower() != "true":
        raise HTTPException(503, "Platform authentication must be enabled")
    encoded = request.headers.get("x-ms-client-principal")
    if not encoded:
        raise HTTPException(401, "An authenticated Entra principal is required")
    try:
        principal = json.loads(base64.b64decode(encoded, validate=True))
        if not isinstance(principal, dict):
            raise ValueError("Invalid principal object")
        claims = principal["claims"]
        if not isinstance(claims, list) or not all(
            isinstance(claim, dict) and isinstance(claim.get("typ"), str) and isinstance(claim.get("val"), str)
            for claim in claims
        ):
            raise ValueError("Invalid claims")
        values = {
            name: [claim["val"] for claim in claims if claim["typ"] == name]
            for name in {"roles", principal.get("role_typ", "roles"), "oid", "tid",
                         "http://schemas.microsoft.com/identity/claims/objectidentifier",
                         "http://schemas.microsoft.com/identity/claims/tenantid"}
        }
        roles = values.get("roles", []) + values.get(principal.get("role_typ", "roles"), [])
        identities = values.get("oid", []) + values.get("http://schemas.microsoft.com/identity/claims/objectidentifier", [])
        tenants = values.get("tid", []) + values.get("http://schemas.microsoft.com/identity/claims/tenantid", [])
    except (ValueError, KeyError, TypeError, binascii.Error) as error:
        raise HTTPException(401, "Invalid platform principal") from error
    if "Claims.Reviewer" not in roles or not identities or resources.settings.tenant_id not in tenants:
        raise HTTPException(403, "The Claims.Reviewer role in the configured tenant is required")
    return identities[0]


def create_app(factory: Callable[[], Resources] = get_resources) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        resource = factory()
        app.state.resources = resource
        try:
            yield
        finally:
            resource.close()

    app = FastAPI(title="Email intake case API", version="0.1.0", lifespan=lifespan)

    def resources() -> Resources:
        return getattr(app.state, "resources", None) or factory()

    def reviewer(request: Request, resource: Resources = Depends(resources)) -> str:
        return actor(request, resource)

    @app.exception_handler(CommandError)
    async def command_error(request: Request, error: CommandError) -> JSONResponse:
        return JSONResponse(status_code=error.status, content={"code": error.code, "detail": str(error)})

    @app.exception_handler(Conflict)
    async def conflict(request: Request, error: Conflict) -> JSONResponse:
        return JSONResponse(status_code=409, content={"code": "concurrent_update", "detail": "Reload and retry the operation"})

    @app.exception_handler(NotFound)
    async def not_found(request: Request, error: NotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content={"code": "not_found", "detail": str(error)})

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        log.error("Unhandled case API failure; path=%s error_type=%s", request.url.path, type(error).__name__)
        return JSONResponse(status_code=500, content={"code": "internal_error", "detail": "Operation failed; consult correlated backend logs"})

    @app.get("/health")
    def health(resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        return {
            "mode": resource.settings.mode, "synthetic_only": resource.settings.synthetic_only,
            "mailbox_enabled": resource.settings.mailbox_enabled,
            "runtime": "durable_functions" if resource.settings.mode == "azure" or resource.settings.local_durable else "local_fixture_worker",
        }

    @app.get("/cases")
    def cases(
        limit: int = Query(50, ge=1, le=100), after: str = Query("", max_length=100),
        status: CaseStatus | None = None, resource: Resources = Depends(resources), principal: str = Depends(reviewer),
    ):
        items = resource.service.list_cases(limit, after, status.value if status else None)
        return {"items": items, "next_after": items[-1].id if len(items) == limit else None}

    @app.get("/cases/{case_id}")
    def case(case_id: str, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        case, _ = resource.service.get(case_id)
        return case

    @app.get("/cases/{case_id}/events")
    def events(
        case_id: str, after: str = Query("", max_length=150), limit: int = Query(100, ge=1, le=100),
        resource: Resources = Depends(resources), principal: str = Depends(reviewer),
    ):
        items = resource.service.events(case_id, after, limit)
        return {"items": items, "next_after": items[-1]["id"] if len(items) == limit else None}

    @app.get("/cases/{case_id}/documents")
    def documents(case_id: str, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        from .evidence import get_json
        from .models import Manifest

        case, _ = resource.service.get(case_id)
        return {"items": [
            attachment for path in case.manifest_paths
            for attachment in Manifest.model_validate(get_json(resource.blobs, path)).attachments
        ]}

    @app.get("/cases/{case_id}/messages")
    def messages(case_id: str, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        from .evidence import get_json
        from .models import Manifest

        case, _ = resource.service.get(case_id)
        return {"items": [Manifest.model_validate(get_json(resource.blobs, path)) for path in case.manifest_paths]}

    @app.get("/cases/{case_id}/messages/{message_key}/original")
    def original(case_id: str, message_key: str, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        return Response(resource.service.original(case_id, message_key), media_type="application/octet-stream", headers={
            "Content-Disposition": 'attachment; filename="original.eml"', "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        })

    @app.get("/cases/{case_id}/sessions")
    def sessions(case_id: str, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        from .store import CASE_DATA

        resource.service.get(case_id)
        return {"items": [record.body for record in resource.store.scan(CASE_DATA, "session", {"caseId": case_id})]}

    @app.get("/cases/{case_id}/audit")
    def audit(case_id: str, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        from .store import CASE_DATA

        resource.service.get(case_id)
        return {"items": [record.body for record in resource.store.scan(CASE_DATA, "audit", {"caseId": case_id})]}

    @app.get("/cases/{case_id}/documents/{document_id}")
    def document(case_id: str, document_id: str, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        metadata, content = resource.service.document(case_id, document_id)
        return Response(content, media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="{document_id}"',
            "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
        })

    @app.get("/cases/{case_id}/handoff")
    def handoff(case_id: str, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        case, _ = resource.service.get(case_id)
        if not case.bundle_path:
            raise CommandError("handoff_not_available", "No completed session bundle is available yet")
        return Response(resource.blobs.get(case.bundle_path), media_type="application/json", headers={"Cache-Control": "no-store"})

    @app.post("/cases/{case_id}/decisions", status_code=202)
    def decision(case_id: str, body: Decision, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        event = resource.service.decision(case_id, body, principal)
        return {"event_id": event["id"], "state": event["state"], "status_url": f"/cases/{case_id}"}

    @app.post("/cases/{case_id}/retry", status_code=202)
    def retry(case_id: str, body: RetryRequest, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        event = resource.service.retry(case_id, body, principal)
        return {"event_id": event["id"], "state": event["state"], "status_url": f"/cases/{case_id}"}

    @app.post("/fixtures/messages", status_code=202)
    def fixture(body: FixtureRequest, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        if not resource.settings.synthetic_only or not body.synthetic:
            raise HTTPException(403, "Fixture upload requires explicitly synthetic data and synthetic-only mode")
        try:
            raw = base64.b64decode(body.raw_mime_base64, validate=True)
        except binascii.Error as error:
            raise HTTPException(422, "Invalid MIME base64") from error
        if len(raw) > resource.settings.max_message_bytes:
            raise HTTPException(413, "MIME exceeds the pilot size limit")
        key = resource.intake.preserve(parse_fixture(raw), "synthetic-fixtures", synthetic=True)
        return {"receipt_key": key, "state": "dispatch_pending", "status_url": "/cases"}

    @app.get("/operations/poison")
    def poison(resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        from .store import INTAKE_INDEX

        return {"items": [record.body for record in resource.store.scan(INTAKE_INDEX, "poison")]}

    @app.post("/operations/poison/{key}/replay", status_code=202)
    def replay(key: str, resource: Resources = Depends(resources), principal: str = Depends(reviewer)):
        resource.service.replay_poison(key, principal)
        return {"state": "replay_pending"}

    return app
