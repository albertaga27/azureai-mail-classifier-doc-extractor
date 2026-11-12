from pathlib import Path
from typing import Any

from common.exceptions import CommandError, Conflict, NotFound
from common.store import CosmosStore as SharedCosmosStore
from common.store import Record, SqliteStore as SharedSqliteStore, Store, Write


CASE_DATA = "case-data"
INTAKE_INDEX = "intake-index"


__all__ = [
    "CASE_DATA", "INTAKE_INDEX", "CommandError", "Conflict", "NotFound",
    "CosmosStore", "Record", "SqliteStore", "Store", "Write",
]


class SqliteStore(SharedSqliteStore):
    def __init__(self, path: Path):
        super().__init__(path, batch_container=CASE_DATA)


class CosmosStore(SharedCosmosStore):
    def __init__(self, endpoint: str, database: str, credential: Any):
        super().__init__(endpoint, database, credential, batch_container=CASE_DATA)
