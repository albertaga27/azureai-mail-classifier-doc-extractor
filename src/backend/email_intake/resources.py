from contextlib import ExitStack
from dataclasses import dataclass, field
from functools import lru_cache

from common.azure import create_credential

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
    stack: ExitStack = field(default_factory=ExitStack, repr=False)

    def close(self) -> None:
        self.stack.close()


def build_resources(settings: Settings) -> Resources:
    settings.validate()
    with ExitStack() as stack:
        graph, credential = None, None
        if settings.mode == "local":
            store = SqliteStore(settings.data_dir / "cases.sqlite3")
            stack.callback(store.close)
            blobs = FileBlobs(settings.data_dir / "evidence")
            queue = (
                AzureQueue("devstoreaccount1", settings.work_queue, None, settings.evidence_connection)
                if settings.local_durable else LocalQueue(store)
            )
            if isinstance(queue, AzureQueue):
                stack.callback(queue.client.close)
            analyzer = FixtureAnalyzer()
        else:
            credential = create_credential(settings.client_id)
            stack.callback(credential.close)
            store = CosmosStore(settings.cosmos_endpoint, settings.cosmos_database, credential)
            stack.callback(store.close)
            blobs = AzureBlobs(settings.evidence_account, settings.evidence_container, credential, settings.evidence_connection)
            stack.callback(blobs.close)
            queue = AzureQueue(settings.evidence_account, settings.work_queue, credential, settings.evidence_connection)
            stack.callback(queue.client.close)
            analyzer = OpenAIAnalyzer(settings, credential)
            stack.callback(analyzer.client.close)
        reader = DocumentReader(settings, credential)
        stack.callback(reader.close)
        service = CaseService(settings, store, blobs, queue)
        intake = Intake(settings, store, blobs, queue)
        if credential is not None:
            graph_credential = credential
            if settings.graph_client_secret:
                from azure.identity import ClientSecretCredential

                graph_credential = ClientSecretCredential(
                    settings.tenant_id, settings.graph_client_id, settings.graph_client_secret,
                )
                stack.callback(graph_credential.close)
            graph = GraphIntake(settings, graph_credential, store, intake)
            stack.callback(graph.http.close)
        processor = Processor(settings, service, blobs, analyzer, reader)
        return Resources(settings, store, blobs, queue, service, intake, processor, graph, stack.pop_all())


@lru_cache(maxsize=1)
def get_resources() -> Resources:
    return build_resources(Settings.from_env())
