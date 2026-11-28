from pathlib import Path
from typing import Any

from common.store import CosmosStore, SqliteStore


CLAIMS_DATA = "claim-runs"


class LocalClaimsStore(SqliteStore):
    def __init__(self, path: Path):
        super().__init__(path, batch_container=CLAIMS_DATA)


class AzureClaimsStore(CosmosStore):
    def __init__(self, endpoint: str, database: str, credential: Any):
        super().__init__(endpoint, database, credential, batch_container=CLAIMS_DATA)