import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from .models import WorkItem
from .store import SqliteStore


log = logging.getLogger(__name__)


class WorkQueue(Protocol):
    def publish(self, item: WorkItem) -> None: ...


@dataclass(frozen=True)
class Delivery:
    id: int
    token: str
    item: WorkItem
    attempts: int


class LocalQueue:
    def __init__(self, store: SqliteStore):
        self.store = store
        with store.lock:
            store.connection.execute(
                "CREATE TABLE IF NOT EXISTS work (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL, "
                "visible REAL NOT NULL DEFAULT 0, token TEXT, attempts INTEGER NOT NULL DEFAULT 0, poison INTEGER NOT NULL DEFAULT 0)"
            )

    def publish(self, item: WorkItem) -> None:
        with self.store.transaction() as connection:
            connection.execute("INSERT INTO work (body) VALUES (?)", (item.model_dump_json(),))

    def receive(self) -> Delivery | None:
        with self.store.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM work WHERE poison=0 AND visible<=? ORDER BY id LIMIT 1", (time.time(),),
            ).fetchone()
            if row is None:
                return None
            token = uuid.uuid4().hex
            attempts = row["attempts"] + 1
            connection.execute(
                "UPDATE work SET token=?, visible=?, attempts=? WHERE id=?",
                (token, time.time() + 120, attempts, row["id"]),
            )
            return Delivery(row["id"], token, WorkItem.model_validate_json(row["body"]), attempts)

    def complete(self, delivery: Delivery) -> None:
        with self.store.transaction() as connection:
            connection.execute("DELETE FROM work WHERE id=? AND token=?", (delivery.id, delivery.token))

    def fail(self, delivery: Delivery) -> None:
        poisoned = delivery.attempts >= 5
        with self.store.transaction() as connection:
            connection.execute(
                "UPDATE work SET visible=?, poison=? WHERE id=? AND token=?",
                (time.time() + 10, int(poisoned), delivery.id, delivery.token),
            )
        if poisoned:
            log.error("Local poison work requires operator replay; delivery_id=%s", delivery.id)


class AzureQueue:
    def __init__(self, account: str, queue: str, credential: Any, connection: str = ""):
        from azure.storage.queue import QueueClient, TextBase64EncodePolicy

        self.client = (
            QueueClient.from_connection_string(connection, queue, message_encode_policy=TextBase64EncodePolicy()) if connection
            else QueueClient(
                f"https://{account}.queue.core.windows.net", queue, credential=credential,
                message_encode_policy=TextBase64EncodePolicy(),
            )
        )

    def publish(self, item: WorkItem) -> None:
        self.client.send_message(item.model_dump_json(), time_to_live=-1)
