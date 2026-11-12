import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from common.azure import is_azure_hosted


def flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name, str(default)).lower()
    if value not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false")
    return value == "true"


@dataclass(frozen=True)
class Settings:
    mode: str = "local"
    data_dir: Path = Path(".email-intake-data")
    synthetic_only: bool = True
    local_durable: bool = False
    local_api_token: str = ""
    mailbox_enabled: bool = False
    mailbox: str = ""
    folder: str = "inbox"
    cutover: str = ""
    tenant_id: str = ""
    client_id: str = ""
    graph_client_id: str = ""
    graph_client_secret: str = ""
    evidence_account: str = ""
    evidence_container: str = "evidence"
    evidence_connection: str = ""
    cosmos_endpoint: str = ""
    cosmos_database: str = "email-intake"
    work_queue: str = "case-work"
    scan_required: bool = False
    openai_endpoint: str = ""
    openai_deployment: str = "gpt-6-luna"
    openai_reasoning_effort: str = "none"
    openai_key: str = ""
    document_endpoint: str = ""
    document_key: str = ""
    max_attachment_bytes: int = 10 * 1024 * 1024
    max_message_bytes: int = 30 * 1024 * 1024
    max_documents: int = 30
    max_model_characters: int = 100_000
    max_messages: int = 30

    @classmethod
    def from_env(cls) -> "Settings":
        settings = cls(
            mode=os.environ.get("EMAIL_INTAKE_MODE", "local"),
            data_dir=Path(os.environ.get("EMAIL_INTAKE_DATA_DIR", ".email-intake-data")).resolve(),
            synthetic_only=flag("EMAIL_INTAKE_SYNTHETIC_ONLY", True),
            local_durable=flag("EMAIL_INTAKE_LOCAL_DURABLE"),
            local_api_token=os.environ.get("EMAIL_INTAKE_LOCAL_API_TOKEN", ""),
            mailbox_enabled=flag("MAILBOX_ENABLED"),
            mailbox=os.environ.get("OFFICE365_USER_EMAIL", ""),
            folder=os.environ.get("OFFICE365_MAILBOX_FOLDER_ID", "inbox"),
            cutover=os.environ.get("MAILBOX_CUTOVER_UTC", ""),
            tenant_id=os.environ.get("MICROSOFT_TENANT_ID", ""),
            client_id=os.environ.get("AZURE_CLIENT_ID", ""),
            graph_client_id=os.environ.get("MICROSOFT_CLIENT_ID", ""),
            graph_client_secret=os.environ.get("MICROSOFT_CLIENT_SECRET", ""),
            evidence_account=os.environ.get("EMAIL_INTAKE_STORAGE_ACCOUNT", ""),
            evidence_container=os.environ.get("EMAIL_INTAKE_EVIDENCE_CONTAINER", "evidence"),
            evidence_connection=os.environ.get("EMAIL_INTAKE_STORAGE_CONNECTION", ""),
            cosmos_endpoint=os.environ.get("COSMOS_ENDPOINT", ""),
            cosmos_database=os.environ.get("COSMOS_DATABASE", "email-intake"),
            work_queue=os.environ.get("EMAIL_INTAKE_WORK_QUEUE", "case-work"),
            scan_required=flag("EMAIL_INTAKE_SCAN_REQUIRED"),
            openai_endpoint=os.environ.get("AZURE_OPENAI_ENDPOINT", ""),
            openai_deployment=os.environ.get("AZURE_OPENAI_DEPLOYMENT_NAME", "gpt-6-luna"),
            openai_reasoning_effort=os.environ.get("AZURE_OPENAI_REASONING_EFFORT", "none"),
            openai_key=os.environ.get("AZURE_OPENAI_API_KEY", ""),
            document_endpoint=os.environ.get("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT", ""),
            document_key=os.environ.get("AZURE_DOCUMENT_INTELLIGENCE_KEY", ""),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.mode not in {"local", "azure"}:
            raise ValueError("EMAIL_INTAKE_MODE must be local or azure")
        if self.openai_reasoning_effort not in {"", "none", "low", "medium", "high", "xhigh"}:
            raise ValueError("AZURE_OPENAI_REASONING_EFFORT must be empty, none, low, medium, high or xhigh")
        if self.mode == "local" and is_azure_hosted():
            raise ValueError("Local synthetic mode must not be hosted in Azure")
        if self.mode == "local" and not self.synthetic_only:
            raise ValueError("Local mode accepts synthetic fixtures only")
        if self.local_durable and (self.mode != "local" or not self.evidence_connection):
            raise ValueError("Local Durable testing requires local mode and an explicit Azurite Storage connection")
        if self.local_durable and len(self.local_api_token) < 32:
            raise ValueError("Local Durable ASGI testing requires an EMAIL_INTAKE_LOCAL_API_TOKEN of at least 32 characters")
        if self.mailbox_enabled:
            if self.mode != "azure" or self.synthetic_only or not self.scan_required:
                raise ValueError("Mailbox intake requires Azure mode and enforced scanning; synthetic mode cannot poll mail")
            if not all((self.mailbox, self.folder, self.cutover)):
                raise ValueError("Mailbox, folder and explicit MAILBOX_CUTOVER_UTC are required")
            cutover = datetime.fromisoformat(self.cutover.replace("Z", "+00:00"))
            if cutover.utcoffset() is None:
                raise ValueError("MAILBOX_CUTOVER_UTC must include a UTC offset")
        if self.mode == "azure" and not all((
            self.evidence_account, self.cosmos_endpoint, self.openai_endpoint,
            self.document_endpoint, self.tenant_id,
        )):
            raise ValueError("Azure mode requires Storage, Cosmos, AI endpoints and tenant configuration")
