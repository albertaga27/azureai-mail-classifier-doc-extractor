import asyncio
import hashlib
import logging
from contextlib import asynccontextmanager
from typing import Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from common.exceptions import CommandError, Conflict, NotFound

from .auth import authorize
from .engine import summary
from .evidence import read_reference, scan_reference
from .models import ClaimUpdate, RetryCommand, ReviewRequest
from .resources import Resources, get_resources
from .review import BundleService


log = logging.getLogger("claim_assessment")


class RequestLimit:
    def __init__(self, app, limit: int = 512 * 1024):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self.limit:
                return await JSONResponse(status_code=413, content={"code": "request_too_large"})(scope, receive, send)
            if not message.get("more_body", False):
                break
        delivered = False

        async def bounded_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        return await self.app(scope, bounded_receive, send)


def create_app(role: Literal["all", "intake", "simulator", "engine"] = "all", factory: Callable[[], Resources] = get_resources) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stopped = asyncio.Event()
        resource = factory()
        app.state.resources = resource

        async def work():
            while not stopped.is_set():
                try:
                    if resource.bus:
                        await asyncio.to_thread(resource.bus.receive, resource.service)
                    await asyncio.to_thread(resource.engine.tick)
                except Exception:
                    log.error("Claims background processing failed; inspect service health and configuration")
                try:
                    await asyncio.wait_for(stopped.wait(), timeout=1)
                except TimeoutError:
                    continue

        worker = asyncio.create_task(work()) if resource.settings.worker_enabled and role in {"all", "engine"} else None
        try:
            yield
        finally:
            stopped.set()
            if worker:
                await worker
            resource.close()

    app = FastAPI(title=f"Claims advisory {role}", version="0.1.0", lifespan=lifespan)
    app.add_middleware(RequestLimit)

    def resources() -> Resources:
        return getattr(app.state, "resources", None) or factory()

    def reviewer(request: Request, resource: Resources = Depends(resources)) -> str:
        return authorize(request, resource.settings, {"Claims.Reviewer"})

    def ingestor(request: Request, resource: Resources = Depends(resources)) -> str:
        return authorize(request, resource.settings, {"Claims.Ingest"})

    @app.exception_handler(CommandError)
    async def command_error(request: Request, error: CommandError):
        return JSONResponse(status_code=error.status, content={"code": error.code, "detail": str(error)})

    @app.exception_handler(Conflict)
    async def conflict(request: Request, error: Conflict):
        return JSONResponse(status_code=409, content={"code": "concurrent_update", "detail": "Reload and retry the identical command"})

    @app.exception_handler(NotFound)
    async def not_found(request: Request, error: NotFound):
        return JSONResponse(status_code=404, content={"code": "not_found", "detail": str(error)})

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception):
        log.error("Claims request failed; path=%s error_type=%s", request.url.path, type(error).__name__)
        return JSONResponse(status_code=500, content={"code": "internal_error", "detail": "Operation failed; consult correlated service logs"})

    @app.get("/health")
    def health(resource: Resources = Depends(resources)):
        return {"service": "claims-advisory", "role": role, "advisory_only": True,
                "mode": resource.settings.mode, "model_mode": resource.settings.model_mode,
                "synthetic_only": resource.settings.synthetic_only, "simulator_enabled": resource.settings.simulator_enabled}

    if role in {"all", "intake"}:
        @app.post("/claim-updates", status_code=202)
        def claim_update(body: ClaimUpdate, resource: Resources = Depends(resources), actor: str = Depends(ingestor)):
            run = resource.service.accept(body)
            return {"claim_id": run["caseId"], "run_id": run["id"], "state": run["state"],
                    "status_url": f"/claims/{run['caseId']}/runs/{run['id']}"}

    if role in {"all", "simulator"}:
        from .simulator import register_simulator

        register_simulator(app, resources, role)

    if role in {"all", "engine"}:
        @app.get("/runs")
        def runs(after: str = "", limit: int = Query(50, ge=1, le=100), resource: Resources = Depends(resources), actor: str = Depends(reviewer)):
            items = resource.service.runs(after=after, limit=limit)
            return {"items": items, "next_after": items[-1]["id"] if len(items) == limit else None}

        @app.get("/claims/{claim_id}/runs/{run_id}")
        def run(claim_id: str, run_id: str, resource: Resources = Depends(resources), actor: str = Depends(reviewer)):
            record = resource.service.get(claim_id, run_id).body
            current = resource.service.get(claim_id, "claim").body["latest_run_id"] == run_id
            return {**record, "is_current": current}

        @app.get("/claims/{claim_id}/runs/{run_id}/bundle")
        def bundle(claim_id: str, run_id: str, resource: Resources = Depends(resources), actor: str = Depends(reviewer)):
            result = BundleService(resource.service, resource.artifacts).get(claim_id, run_id)
            return Response(result.model_dump_json(), media_type="application/json", headers={
                "Content-Disposition": f'attachment; filename="{run_id}.json"', "Cache-Control": "no-store",
            })

        @app.get("/claims/{claim_id}/runs/{run_id}/summary")
        def readable(claim_id: str, run_id: str, resource: Resources = Depends(resources), actor: str = Depends(reviewer)):
            result = BundleService(resource.service, resource.artifacts).get(claim_id, run_id)
            return Response(summary(result), media_type="text/markdown", headers={"Cache-Control": "no-store"})

        @app.get("/claims/{claim_id}/runs/{run_id}/documents/{document_id}")
        def document(claim_id: str, run_id: str, document_id: str, resource: Resources = Depends(resources), actor: str = Depends(reviewer)):
            update = ClaimUpdate.model_validate(resource.service.get(claim_id, run_id).body["event"])
            reference = next((item for item in update.documents if item.document_id == document_id), None)
            if reference is None:
                raise NotFound("Document does not belong to this claim update")
            if resource.settings.mode == "azure" and scan_reference(resource.source, reference) != "No threats found":
                raise HTTPException(423, "Evidence requires a clean scan verdict")
            content = read_reference(resource.source, reference)
            if hashlib.sha256(content).hexdigest() != reference.sha256:
                raise HTTPException(409, "Evidence integrity no longer matches this assessment")
            return Response(content, media_type="application/octet-stream", headers={
                "Content-Disposition": f'attachment; filename="{reference.document_id}"', "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            })

        @app.post("/claims/{claim_id}/runs/{run_id}/reviews")
        def review(claim_id: str, run_id: str, body: ReviewRequest, resource: Resources = Depends(resources), actor: str = Depends(reviewer)):
            return BundleService(resource.service, resource.artifacts).review(claim_id, run_id, body, actor)

        @app.post("/claims/{claim_id}/runs/{run_id}/retry", status_code=202)
        def retry(claim_id: str, run_id: str, body: RetryCommand, resource: Resources = Depends(resources), actor: str = Depends(reviewer)):
            return resource.service.retry(claim_id, run_id, body, actor)

    return app


def create_engine_app() -> FastAPI:
    return create_app("engine")