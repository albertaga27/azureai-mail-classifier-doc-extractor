import os
from contextlib import ExitStack
from dataclasses import dataclass, field
from functools import cached_property, lru_cache

from azure.core.credentials import TokenCredential

from common.azure import create_credential
from common.blobs import AzureBlobs, Blobs, FileBlobs
from common.exceptions import NotFound
from common.ocr import DocumentReader

from .agents import AzureAssessors, FixtureAssessors
from .config import Settings
from .engine import Engine
from .evidence import EvidenceReader
from .messaging import ClaimBus
from .models import EvidenceRef
from .persistence import AzureClaimsStore, LocalClaimsStore
from .service import ClaimService


class AzureEvidence(AzureBlobs):
    def read_reference(self, reference: EvidenceRef) -> bytes:
        from azure.core.exceptions import ResourceNotFoundError

        blob = self.container.get_blob_client(reference.blob_name, version_id=reference.version_id)
        try:
            if blob.get_blob_properties().size > 10 * 1024 * 1024:
                raise ValueError("Evidence exceeds the configured document size limit")
            return blob.download_blob(max_concurrency=1).readall()
        except ResourceNotFoundError as error:
            raise NotFound("Claim evidence not found") from error

    def scan_reference(self, reference: EvidenceRef) -> str:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            return self.container.get_blob_client(reference.blob_name, version_id=reference.version_id).get_blob_tags().get(
                "Malware Scanning scan result", "pending",
            )
        except ResourceNotFoundError as error:
            raise NotFound("Claim evidence not found") from error


@dataclass
class Resources:
    settings: Settings
    service: ClaimService
    source: Blobs
    artifacts: Blobs
    reader: EvidenceReader
    credential: TokenCredential | None = None
    bus: ClaimBus | None = None
    stack: ExitStack = field(default_factory=ExitStack)

    @cached_property
    def engine(self) -> Engine:
        if self.settings.mode == "local":
            from langgraph.checkpoint.sqlite import SqliteSaver

            saver = self.stack.enter_context(SqliteSaver.from_conn_string(str(self.settings.data_dir / "graph-checkpoints.sqlite3")))
        else:
            from langchain_azure_cosmosdb import CosmosDBSaverSync

            if os.getenv("COSMOSDB_KEY"):
                raise ValueError("Checkpoint access must use managed identity, not COSMOSDB_KEY")
            if not isinstance(self.service.store, AzureClaimsStore):
                raise TypeError("Azure checkpoints require the Azure claims store")
            self.service.store.database.get_container_client(self.settings.checkpoint_container).read()
            saver = CosmosDBSaverSync(
                database_name=self.settings.cosmos_database, container_name=self.settings.checkpoint_container,
                endpoint=self.settings.cosmos_endpoint,
            )
            self.stack.callback(saver.client.close)
        assessors = FixtureAssessors() if self.settings.model_mode == "fixture" else AzureAssessors(self.settings, self.credential)
        return Engine(self.service, self.reader, assessors, self.artifacts, saver)

    def close(self) -> None:
        self.stack.close()


def build_resources(settings: Settings) -> Resources:
    settings.validate()
    with ExitStack() as stack:
        credential, bus = None, None
        if settings.mode == "local":
            store = LocalClaimsStore(settings.data_dir / "claim-runs.sqlite3")
            stack.callback(store.close)
            source = FileBlobs(settings.evidence_dir)
            artifacts = FileBlobs(settings.data_dir / "artifacts")
        else:
            if settings.client_id:
                if os.getenv("AZURE_CLIENT_ID", settings.client_id) != settings.client_id:
                    raise ValueError("Checkpoint and workload managed identities must match")
                os.environ["AZURE_CLIENT_ID"] = settings.client_id
            credential = create_credential(settings.client_id)
            stack.callback(credential.close)
            store = AzureClaimsStore(settings.cosmos_endpoint, settings.cosmos_database, credential)
            stack.callback(store.close)
            source = AzureEvidence(settings.storage_account, settings.evidence_container, credential)
            stack.callback(source.close)
            artifacts = AzureBlobs(settings.storage_account, settings.artifact_container, credential)
            stack.callback(artifacts.close)
            bus = ClaimBus(settings.servicebus_namespace, settings.queue_name, credential)
            stack.callback(bus.client.close)
        if settings.model_mode == "azure" and credential is None:
            credential = create_credential(settings.client_id)
            stack.callback(credential.close)
        ocr = DocumentReader(settings.document_endpoint, credential) if settings.document_endpoint else None
        if ocr is not None:
            stack.callback(ocr.close)
        service = ClaimService(settings, store, bus)
        reader = EvidenceReader(settings, source, artifacts, ocr)
        return Resources(settings, service, source, artifacts, reader, credential, bus, stack.pop_all())


@lru_cache(maxsize=1)
def get_resources() -> Resources:
    return build_resources(Settings.from_env())