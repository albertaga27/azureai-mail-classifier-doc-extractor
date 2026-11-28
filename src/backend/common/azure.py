import os
from collections.abc import Callable

from azure.core.credentials import TokenCredential
from azure.identity import DefaultAzureCredential, ManagedIdentityCredential, get_bearer_token_provider


COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"


def is_azure_hosted() -> bool:
    return bool(os.getenv("WEBSITE_SITE_NAME") or os.getenv("CONTAINER_APP_NAME"))


def create_credential(client_id: str = "") -> DefaultAzureCredential | ManagedIdentityCredential:
    if is_azure_hosted():
        return ManagedIdentityCredential(client_id=client_id or None)
    return DefaultAzureCredential(managed_identity_client_id=client_id or None)


def cognitive_token_provider(credential: TokenCredential | None) -> Callable[[], str]:
    if credential is None:
        raise ValueError("An Azure AI credential is required when no API key is configured")
    return get_bearer_token_provider(credential, COGNITIVE_SCOPE)


def openai_base_url(endpoint: str) -> str:
    return f"{endpoint.rstrip('/')}/openai/v1/"