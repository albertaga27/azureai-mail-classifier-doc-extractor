import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Protocol

from .exceptions import Conflict


@dataclass(frozen=True)
class Record:
    body: dict[str, Any]
    etag: str


@dataclass(frozen=True)
class Write:
    body: dict[str, Any]
    etag: str | None = None


class Store(Protocol):
    def get(self, container: str, partition: str, item_id: str) -> Record | None: ...
    def create(self, container: str, partition: str, body: dict[str, Any]) -> None: ...
    def replace(self, container: str, partition: str, body: dict[str, Any], etag: str) -> None: ...
    def batch(self, case_id: str, writes: list[Write]) -> None: ...
    def scan(
        self, container: str, kind: str, filters: dict[str, Any] | None = None,
        limit: int = 100, after: str = "",
    ) -> list[Record]: ...


def _validate_batch(writes: list[Write]) -> None:
    if len(writes) > 100:
        raise ValueError("A transaction cannot exceed 100 operations")


class SqliteStore:
    """Persistent local adapter with the same conditional-write contract as Cosmos."""

    def __init__(self, path: Path, *, batch_container: str):
        self.batch_container = batch_container
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.connection.execute(
            "CREATE TABLE IF NOT EXISTS records (container TEXT, partition_key TEXT, id TEXT, "
            "body TEXT NOT NULL, etag TEXT NOT NULL, PRIMARY KEY (container, partition_key, id))"
        )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
            except BaseException:
                self.connection.rollback()
                raise
            else:
                self.connection.commit()

    def get(self, container: str, partition: str, item_id: str) -> Record | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT body, etag FROM records WHERE container=? AND partition_key=? AND id=?",
                (container, partition, item_id),
            ).fetchone()
        return Record(json.loads(row["body"]), row["etag"]) if row else None

    def _write(self, connection: sqlite3.Connection, container: str, partition: str, write: Write) -> None:
        body = json.dumps(write.body, ensure_ascii=True)
        etag = uuid.uuid4().hex
        if write.etag is None:
            try:
                connection.execute(
                    "INSERT INTO records VALUES (?, ?, ?, ?, ?)",
                    (container, partition, write.body["id"], body, etag),
                )
            except sqlite3.IntegrityError as error:
                raise Conflict("Record already exists") from error
        else:
            result = connection.execute(
                "UPDATE records SET body=?, etag=? WHERE container=? AND partition_key=? AND id=? AND etag=?",
                (body, etag, container, partition, write.body["id"], write.etag),
            )
            if result.rowcount != 1:
                raise Conflict("Record revision changed")

    def create(self, container: str, partition: str, body: dict[str, Any]) -> None:
        with self.transaction() as connection:
            self._write(connection, container, partition, Write(body))

    def replace(self, container: str, partition: str, body: dict[str, Any], etag: str) -> None:
        with self.transaction() as connection:
            self._write(connection, container, partition, Write(body, etag))

    def batch(self, case_id: str, writes: list[Write]) -> None:
        _validate_batch(writes)
        with self.transaction() as connection:
            for write in writes:
                self._write(connection, self.batch_container, case_id, write)

    def scan(
        self, container: str, kind: str, filters: dict[str, Any] | None = None,
        limit: int = 100, after: str = "",
    ) -> list[Record]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT body, etag FROM records WHERE container=? AND id>? ORDER BY id",
                (container, after),
            ).fetchall()
        records = [Record(json.loads(row["body"]), row["etag"]) for row in rows]
        return [
            record for record in records
            if record.body.get("kind") == kind
            and all(record.body.get(key) == value for key, value in (filters or {}).items())
        ][:limit]

    def close(self) -> None:
        self.connection.close()


class CosmosStore:
    def __init__(self, endpoint: str, database: str, credential: Any, *, batch_container: str):
        from azure.cosmos import CosmosClient

        self.batch_container = batch_container
        self.client = CosmosClient(endpoint, credential=credential, logging_enable=False)
        self.database = self.client.get_database_client(database)

    def get(self, container: str, partition: str, item_id: str) -> Record | None:
        from azure.cosmos.exceptions import CosmosResourceNotFoundError

        try:
            item = self.database.get_container_client(container).read_item(item_id, partition_key=partition)
        except CosmosResourceNotFoundError:
            return None
        return self._record(item)

    @staticmethod
    def _record(item: dict[str, Any]) -> Record:
        return Record({key: value for key, value in item.items() if not key.startswith("_")}, item["_etag"])

    def create(self, container: str, partition: str, body: dict[str, Any]) -> None:
        from azure.cosmos.exceptions import CosmosResourceExistsError

        try:
            self.database.get_container_client(container).create_item(body)
        except CosmosResourceExistsError as error:
            raise Conflict("Record already exists") from error

    def replace(self, container: str, partition: str, body: dict[str, Any], etag: str) -> None:
        from azure.core import MatchConditions
        from azure.cosmos.exceptions import CosmosHttpResponseError

        try:
            self.database.get_container_client(container).replace_item(
                body["id"], body, etag=etag, match_condition=MatchConditions.IfNotModified,
            )
        except CosmosHttpResponseError as error:
            if error.status_code == 412:
                raise Conflict("Record revision changed") from error
            raise

    def batch(self, case_id: str, writes: list[Write]) -> None:
        from azure.cosmos.exceptions import CosmosBatchOperationError

        _validate_batch(writes)
        operations = [
            ("create", (write.body,), {}) if write.etag is None
            else ("replace", (write.body["id"], write.body), {"if_match_etag": write.etag})
            for write in writes
        ]
        try:
            self.database.get_container_client(self.batch_container).execute_item_batch(operations, partition_key=case_id)
        except CosmosBatchOperationError as error:
            if error.status_code in (409, 412):
                raise Conflict("Case transaction conflicted") from error
            raise

    def scan(
        self, container: str, kind: str, filters: dict[str, Any] | None = None,
        limit: int = 100, after: str = "",
    ) -> list[Record]:
        parameters: list[dict[str, Any]] = [{"name": "@kind", "value": kind}, {"name": "@after", "value": after}]
        clauses = ["c.kind = @kind", "c.id > @after"]
        for index, (key, value) in enumerate((filters or {}).items()):
            if not key.replace("_", "").isalnum():
                raise ValueError("Invalid query field")
            clauses.append(f"c.{key} = @p{index}")
            parameters.append({"name": f"@p{index}", "value": value})
        if not 1 <= limit <= 200:
            raise ValueError("Invalid query limit")
        query = f"SELECT TOP {limit} * FROM c WHERE {' AND '.join(clauses)} ORDER BY c.id"
        return [
            self._record(item) for item in self.database.get_container_client(container).query_items(
                query, parameters=parameters, enable_cross_partition_query=True,
            )
        ]

    def close(self) -> None:
        self.client.close()