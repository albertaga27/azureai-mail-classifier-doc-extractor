import json

from azure.servicebus import NEXT_AVAILABLE_SESSION, ServiceBusClient, ServiceBusMessage
from azure.servicebus.exceptions import OperationTimeoutError, SessionCannotBeLockedError

from .service import ClaimService


class ClaimBus:
    def __init__(self, namespace: str, queue_name: str, credential):
        self.client = ServiceBusClient(namespace, credential, logging_enable=False)
        self.queue_name = queue_name

    def publish(self, claim_id: str, run_id: str) -> None:
        with self.client.get_queue_sender(self.queue_name) as sender:
            sender.send_messages(ServiceBusMessage(
                json.dumps({"claim_id": claim_id, "run_id": run_id}),
                session_id=claim_id, message_id=run_id, content_type="application/json",
            ))

    def receive(self, service: ClaimService) -> int:
        try:
            with self.client.get_queue_receiver(
                self.queue_name, session_id=NEXT_AVAILABLE_SESSION, max_wait_time=1,
            ) as receiver:
                messages = receiver.receive_messages(max_message_count=10, max_wait_time=1)
                for message in messages:
                    try:
                        payload = json.loads(str(message))
                        if set(payload) != {"claim_id", "run_id"} or message.session_id != payload["claim_id"]:
                            raise ValueError("Invalid work notification")
                    except (ValueError, TypeError):
                        receiver.dead_letter_message(message, reason="InvalidClaimNotification")
                        continue
                    service.receive(payload["claim_id"], payload["run_id"])
                    receiver.complete_message(message)
                return len(messages)
        except (OperationTimeoutError, SessionCannotBeLockedError):
            return 0