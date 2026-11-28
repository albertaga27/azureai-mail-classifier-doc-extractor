import logging
import os

import azure.functions as func

from claim_assessment.api import create_app
from claim_assessment.resources import get_resources


role = os.getenv("CLAIMS_FUNCTION_ROLE", "intake")
if role not in {"intake", "simulator"}:
    raise ValueError("CLAIMS_FUNCTION_ROLE must be intake or simulator")

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
api = create_app("intake" if role == "intake" else "simulator")
asgi = func.AsgiMiddleware(api)


@app.route(route="{*route}", methods=["GET", "POST", "OPTIONS"])
async def claims_http(req: func.HttpRequest, context: func.Context) -> func.HttpResponse:
    return await asgi.handle_async(req, context)


if role == "intake":
    @app.timer_trigger(schedule="0 */1 * * * *", arg_name="timer", run_on_startup=False, use_monitor=True)
    def reconcile_claim_updates(timer: func.TimerRequest) -> None:
        published = get_resources().service.publish_pending()
        logging.getLogger("claim_assessment").info("Reconciled claim notifications; count=%s", published)