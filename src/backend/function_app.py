import asyncio
import logging
import uuid
from datetime import timedelta

import azure.durable_functions as df
import azure.functions as func
from azure.durable_functions.models.Task import TimerTask

from email_intake.api import create_app
from email_intake.models import SessionContext, WorkItem
from email_intake.resources import Resources, get_resources
from email_intake.worker import reconcile


log = logging.getLogger("email_intake")
logging.getLogger("azure").setLevel(logging.WARNING)
app = df.DFApp(http_auth_level=func.AuthLevel.ANONYMOUS)
api = create_app()
asgi = func.AsgiMiddleware(api)
RETRY = df.RetryOptions(first_retry_interval_in_milliseconds=15_000, max_number_of_attempts=3)


@app.route(route="{*route}", methods=["GET", "POST", "OPTIONS"])
async def http_api(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    return await asgi.handle_async(req, context)


@app.timer_trigger(schedule="%MAILBOX_POLL_SCHEDULE%", arg_name="timer", run_on_startup=False, use_monitor=True)
def mailbox_poll(timer: func.TimerRequest) -> None:
    resources = get_resources()
    if resources.graph and resources.settings.mailbox_enabled:
        log.info("Mailbox delta intake stored %s notifications", resources.graph.poll())


@app.timer_trigger(schedule="0 */1 * * * *", arg_name="timer", run_on_startup=False, use_monitor=True)
def reconcile_pending(timer: func.TimerRequest) -> None:
    reconcile(get_resources())


@app.queue_trigger(arg_name="message", queue_name="%EMAIL_INTAKE_WORK_QUEUE%", connection="EvidenceStorage")
@app.durable_client_input(client_name="client")
async def case_dispatch(message: func.QueueMessage, client: df.DurableOrchestrationClient) -> None:
    item = WorkItem.model_validate_json(message.get_body())
    await dispatch_case(get_resources(), item, client)


async def dispatch_case(resources: Resources, item: WorkItem, client: df.DurableOrchestrationClient) -> None:
    case_id = await asyncio.to_thread(resources.service.associate, item.key) if item.kind == "receipt" else item.key
    owner = uuid.uuid4().hex
    if not await asyncio.to_thread(resources.service.claim_dispatch, case_id, owner):
        return
    release_lease = True
    try:
        case, _ = await asyncio.to_thread(resources.service.get, case_id)
        instance_id = f"{case_id}-g{case.generation}"
        status = await client.get_status(instance_id)
        # The Python SDK represents a missing instance as an empty status object.
        if status is not None and status.runtime_status is None:
            if status.instance_id:
                raise RuntimeError("Durable returned an incomplete status for an identified instance")
            status = None
        if status is not None and status.runtime_status in {
            df.OrchestrationRuntimeStatus.Completed, df.OrchestrationRuntimeStatus.Failed,
            df.OrchestrationRuntimeStatus.Terminated, df.OrchestrationRuntimeStatus.Canceled,
        }:
            generation = await asyncio.to_thread(resources.service.restart_generation, case_id)
            instance_id = f"{case_id}-g{generation}"
            status = None
        if status is None:
            release_lease = False
            await client.start_new("case_lifecycle", instance_id, {"case_id": case_id})
            return
        await client.raise_event(instance_id, "case_work", {"case_id": case_id})
    finally:
        if release_lease:
            await asyncio.to_thread(resources.service.release_dispatch, case_id, owner)


@app.queue_trigger(arg_name="message", queue_name="%EMAIL_INTAKE_WORK_QUEUE%-poison", connection="EvidenceStorage")
def poison_work(message: func.QueueMessage) -> None:
    item = WorkItem.model_validate_json(message.get_body())
    key = get_resources().service.record_poison(item)
    log.error("Poison work persisted for operator replay; poison_key=%s", key)


@app.orchestration_trigger(context_name="context")
def case_lifecycle(context: df.DurableOrchestrationContext):
    payload = context.get_input()
    if not isinstance(payload, dict) or not isinstance(payload.get("case_id"), str):
        raise ValueError("The lifecycle requires a case_id")
    case_id = payload["case_id"]
    for _ in range(20):
        try:
            session = yield context.call_activity_with_retry("prepare_session", RETRY, case_id)
            if session:
                for poll in range(120):
                    read = yield context.call_activity_with_retry("read_evidence", RETRY, session)
                    if not read["pending"]:
                        break
                    yield context.create_timer(context.current_utc_datetime + timedelta(seconds=5))
                else:
                    raise TimeoutError("Document or malware scanning timed out")
                yield context.call_activity_with_retry("analyze_evidence", RETRY, session)
                yield context.call_activity_with_retry("finish_session", RETRY, session)
                continue
        except Exception:
            if not context.is_replaying:
                log.exception("Durable case session failed; case_id=%s", case_id)
            yield context.call_activity_with_retry("record_failure", RETRY, case_id)
        wake = context.wait_for_external_event("case_work")
        timer = context.create_timer(context.current_utc_datetime + timedelta(minutes=5))
        winner = yield context.task_any([wake, timer])
        if winner == wake:
            if not isinstance(timer, TimerTask):
                raise TypeError("Durable create_timer did not return a cancellable timer")
            timer.cancel()
    context.continue_as_new({"case_id": case_id})


@app.activity_trigger(input_name="case_id")
def prepare_session(case_id: str):
    session = get_resources().service.begin_session(case_id)
    return session.model_dump() if session else None


@app.activity_trigger(input_name="session")
def read_evidence(session: dict):
    return get_resources().processor.read(SessionContext.model_validate(session))


@app.activity_trigger(input_name="session")
def analyze_evidence(session: dict) -> None:
    get_resources().processor.analyze(SessionContext.model_validate(session))


@app.activity_trigger(input_name="session")
def finish_session(session: dict) -> str:
    return get_resources().processor.finish(SessionContext.model_validate(session))


@app.activity_trigger(input_name="case_id")
def record_failure(case_id: str) -> None:
    get_resources().service.fail_session(case_id, "durable_activity_retries_exhausted")
