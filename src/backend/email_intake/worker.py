import argparse
import logging
import time
import uuid

from .models import WorkItem
from .queue import LocalQueue
from .resources import Resources, get_resources
from .store import INTAKE_INDEX


log = logging.getLogger(__name__)


def reconcile(resources: Resources) -> None:
    resources.intake.reconcile()
    for case_id in resources.service.pending_cases():
        resources.queue.publish(WorkItem(kind="case", key=case_id))
    for record in resources.store.scan(INTAKE_INDEX, "poison", {"state": "replay_pending"}):
        resources.queue.publish(WorkItem.model_validate(record.body["work"]))
        resources.store.replace(INTAKE_INDEX, record.body["key"], {**record.body, "state": "replayed"}, record.etag)


def tick(resources: Resources, limit: int = 100) -> int:
    if resources.settings.mode != "local" or not isinstance(resources.queue, LocalQueue):
        raise ValueError("This runner is synthetic-local only; Azure uses Durable Functions")
    count = 0
    while count < limit:
        delivery = resources.queue.receive()
        if delivery is None:
            break
        case_id = None
        owner = uuid.uuid4().hex
        claimed = False
        try:
            case_id = resources.service.associate(delivery.item.key) if delivery.item.kind == "receipt" else delivery.item.key
            claimed = resources.service.claim_dispatch(case_id, owner)
            if claimed:
                while context := resources.service.begin_session(case_id):
                    if resources.processor.read(context)["pending"]:
                        raise ValueError("Local fixtures must not start remote document operations")
                    resources.processor.analyze(context)
                    resources.processor.finish(context)
            resources.queue.complete(delivery)
        except Exception:
            log.exception("Local work failed; delivery_id=%s case_id=%s", delivery.id, case_id)
            resources.queue.fail(delivery)
            if delivery.attempts >= 5:
                resources.service.record_poison(delivery.item)
            if case_id and claimed:
                resources.service.fail_session(case_id, "local_processing_failed")
            raise
        finally:
            if case_id and claimed:
                resources.service.release_dispatch(case_id, owner)
        count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Synthetic local worker; not a Durable runtime emulator")
    parser.add_argument("--once", action="store_true")
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    resources = get_resources()
    while True:
        reconcile(resources)
        count = tick(resources)
        if options.once:
            print(f"Processed {count} local deliveries")
            return
        time.sleep(2)


if __name__ == "__main__":
    main()
