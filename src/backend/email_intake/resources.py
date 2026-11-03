from dataclasses import dataclass
from functools import lru_cache

from .config import Settings
from .evidence import AzureBlobs, Blobs, FileBlobs
from .graph import GraphIntake
from .intake import Intake
from .processing import Processor
from .providers import DocumentReader, FixtureAnalyzer, OpenAIAnalyzer
from .queue import AzureQueue, LocalQueue, WorkQueue
from .service import CaseService
from .store import CosmosStore, SqliteStore, Store


@dataclass
class Resources:
    settings: Settings
    store: Store
    blobs: Blobs
    queue: WorkQueue
    service: CaseService
    intake: Intake
    processor: Processor
    graph: GraphIntake | None = None


def build_resources(settings: Settings) -> Resources:
    settings.validate()
    graph = None
    if settings.mode == "local":
        store = SqliteStore(settings.data_dir / "cases.sqlite3")
        blobs = FileBlobs(settings.data_dir / "evidence")
        queue = (
            AzureQueue("devstoreaccount1", settings.work_queue, None, settings.evidence_connection)
            if settings.local_durable else LocalQueue(store)
        )
        analyzer = FixtureAnalyzer()
        reader = DocumentReader(settings)
        service = CaseService(settings, store, blobs, queue)
        intake = Intake(settings, store, blobs, queue)
    else:
        from azure.identity import ClientSecretCredential, DefaultAzureCredential

        credential = DefaultAzureCredential(managed_identity_client_id=settings.client_id or None)
        store = CosmosStore(settings.cosmos_endpoint, settings.cosmos_database, credential)
        blobs = AzureBlobs(settings.evidence_account, settings.evidence_container, credential, settings.evidence_connection)
        queue = AzureQueue(settings.evidence_account, settings.work_queue, credential, settings.evidence_connection)
        analyzer = OpenAIAnalyzer(settings, credential)
        reader = DocumentReader(settings, credential)
        service = CaseService(settings, store, blobs, queue)
        intake = Intake(settings, store, blobs, queue)
        graph_credential = credential
        if settings.graph_client_secret:
            graph_credential = ClientSecretCredential(
                settings.tenant_id, settings.graph_client_id, settings.graph_client_secret,
            )
        graph = GraphIntake(settings, graph_credential, store, intake)
    return Resources(
        settings, store, blobs, queue, service, intake,
        Processor(settings, service, blobs, analyzer, reader), graph,
    )


@lru_cache(maxsize=1)
def get_resources() -> Resources:
    return build_resources(Settings.from_env())
