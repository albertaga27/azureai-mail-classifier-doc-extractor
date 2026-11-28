import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from common.azure import is_azure_hosted


def flag(name: str, default: bool) -> bool:
    value = os.getenv(name, str(default)).lower()
    if value not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false")
    return value == "true"


@dataclass(frozen=True)
class Settings:
    mode: Literal["local", "azure"] = "local"
    model_mode: Literal["fixture", "azure"] = "fixture"
    data_dir: Path = Path(".claims-data")
    evidence_dir: Path = Path("tests/fixtures/claim-evidence")
    synthetic_only: bool = True
    simulator_enabled: bool = False
    worker_enabled: bool = False
    require_local_token: bool = False
    local_api_token: str = ""
    tenant_id: str = ""
    api_audience: str = ""
    client_id: str = ""
    storage_account: str = ""
    evidence_container: str = "claim-evidence"
    artifact_container: str = "claim-artifacts"
    cosmos_endpoint: str = ""
    cosmos_database: str = "claims-assessment"
    checkpoint_container: str = "graph-checkpoints"
    servicebus_namespace: str = ""
    queue_name: str = "claim-updates"
    openai_endpoint: str = ""
    openai_deployment: str = "gpt-6-luna"
    openai_api_version: str = "v1"
    openai_reasoning_effort: str = "low"
    document_endpoint: str = ""
    max_document_bytes: int = 10 * 1024 * 1024
    max_text_characters: int = 100_000
    lease_seconds: int = 90
    poll_seconds: float = 5

    def validate(self) -> None:
        if self.mode not in {"local", "azure"} or self.model_mode not in {"fixture", "azure"}:
            raise ValueError("Invalid claims runtime or model mode")
        if self.openai_reasoning_effort not in {"", "none", "low", "medium", "high", "xhigh"}:
            raise ValueError("CLAIMS_OPENAI_REASONING_EFFORT must be empty, none, low, medium, high or xhigh")
        if is_azure_hosted() and self.mode == "local":
            raise ValueError("Local fixture storage is not permitted in Azure")
        if self.mode == "azure":
            if self.model_mode != "azure":
                raise ValueError("Azure claims processing cannot use fixture assessments")
            required = [self.tenant_id, self.api_audience, self.storage_account, self.cosmos_endpoint,
                        self.servicebus_namespace, self.document_endpoint]
            if not all(required):
                raise ValueError("Azure claims endpoints and API authentication must be configured")
            if self.cosmos_database == "email-intake" or self.queue_name in {"case-work", "case-work-poison"}:
                raise ValueError("Claims state and queues must be isolated from FNOL")
        if self.model_mode == "azure" and not self.openai_endpoint:
            raise ValueError("A direct Azure OpenAI endpoint is required")
        if self.require_local_token and len(self.local_api_token) < 32:
            raise ValueError("CLAIMS_LOCAL_API_TOKEN must contain at least 32 characters")
        if self.evidence_container == self.artifact_container:
            raise ValueError("Source evidence and generated artifacts require separate containers")

    @classmethod
    def from_env(cls):
        mode = os.getenv("CLAIMS_MODE", "local")
        model_mode = os.getenv("CLAIMS_MODEL_MODE", "azure" if mode == "azure" else "fixture")
        values = {
            "mode": mode, "model_mode": model_mode,
            "data_dir": Path(os.getenv("CLAIMS_DATA_DIR", ".claims-data")),
            "evidence_dir": Path(os.getenv("CLAIMS_EVIDENCE_DIR", "tests/fixtures/claim-evidence")),
            "synthetic_only": flag("CLAIMS_SYNTHETIC_ONLY", True),
            "simulator_enabled": flag("CLAIMS_SIMULATOR_ENABLED", False),
            "worker_enabled": flag("CLAIMS_WORKER_ENABLED", False),
            "require_local_token": flag("CLAIMS_REQUIRE_LOCAL_TOKEN", False),
        }
        for field in ["local_api_token", "tenant_id", "api_audience", "client_id", "storage_account",
                      "evidence_container", "artifact_container", "cosmos_endpoint", "cosmos_database",
                      "checkpoint_container", "servicebus_namespace", "queue_name", "openai_endpoint",
                      "openai_deployment", "openai_api_version", "openai_reasoning_effort", "document_endpoint"]:
            name = f"CLAIMS_{field.upper()}"
            if name in os.environ:
                values[field] = os.environ[name]
        settings = cls(**values)
        settings.validate()
        return settings