import asyncio

from azure.durable_functions.models.DurableOrchestrationStatus import DurableOrchestrationStatus

from email_intake.models import WorkItem
from email_intake.store import CASE_DATA
from conftest import ingest


class Client:
    def __init__(self, status):
        self.status = status
        self.started = []
        self.signals = []

    async def get_status(self, instance_id):
        return self.status

    async def start_new(self, name, instance_id, payload):
        self.started.append((name, instance_id, payload))
        return instance_id

    async def raise_event(self, instance_id, name, payload):
        self.signals.append((instance_id, name, payload))


def test_real_sdk_missing_status_starts_once_without_premature_signal(resources):
    from function_app import dispatch_case

    case_id = ingest(resources)
    client = Client(DurableOrchestrationStatus.from_json("No instance found"))
    item = WorkItem(kind="case", key=case_id)
    asyncio.run(dispatch_case(resources, item, client))
    asyncio.run(dispatch_case(resources, item, client))
    assert len(client.started) == 1
    assert client.signals == []
    assert client.started[0][1] == f"{case_id}-g1"


def test_existing_runtime_is_signaled_not_replaced(resources):
    from function_app import dispatch_case

    case_id = ingest(resources)
    client = Client(DurableOrchestrationStatus.from_json({
        "instanceId": f"{case_id}-g1", "runtimeStatus": "Running",
    }))
    asyncio.run(dispatch_case(resources, WorkItem(kind="case", key=case_id), client))
    assert client.started == []
    assert len(client.signals) == 1


def test_terminal_runtime_uses_new_generation_not_new_case(resources):
    from function_app import dispatch_case

    case_id = ingest(resources)
    client = Client(DurableOrchestrationStatus.from_json({
        "instanceId": f"{case_id}-g1", "runtimeStatus": "Failed",
    }))
    asyncio.run(dispatch_case(resources, WorkItem(kind="case", key=case_id), client))
    assert client.started[0][1] == f"{case_id}-g2"
    assert len(resources.service.list_cases(100, "")) == 1
