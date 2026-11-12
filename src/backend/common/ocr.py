import logging
from typing import Any
from urllib.parse import urlparse

import requests
from azure.core.credentials import TokenCredential

from .azure import COGNITIVE_SCOPE
from .blobs import Blobs, get_json, put_json


log = logging.getLogger(__name__)


class DocumentAnalysisFailed(Exception):
    """The document service completed without a usable analysis result."""


class DocumentReader:
    def __init__(self, endpoint: str, credential: TokenCredential | None = None, *, key: str = ""):
        self.endpoint = endpoint.rstrip("/")
        self.credential = credential
        self.key = key
        self.http = requests.Session()

    def _headers(self) -> dict[str, str]:
        if self.key:
            return {"Ocp-Apim-Subscription-Key": self.key}
        if self.credential is None:
            raise ValueError("Document Intelligence credentials are not configured")
        token = self.credential.get_token(COGNITIVE_SCOPE)
        return {"Authorization": f"Bearer {token.token}"}

    def start(self, content: bytes) -> str:
        response = self.http.post(
            f"{self.endpoint}/documentintelligence/documentModels/prebuilt-layout:analyze",
            params={
                "api-version": "2024-11-30", "outputContentFormat": "markdown",
                "stringIndexType": "unicodeCodePoint",
            },
            headers={**self._headers(), "Content-Type": "application/octet-stream"},
            data=content, timeout=45, allow_redirects=False,
        )
        response.raise_for_status()
        operation = response.headers.get("Operation-Location", "")
        if not operation:
            raise ValueError("Document Intelligence did not return an operation reference")
        self._validate_operation(operation)
        return operation

    def _validate_operation(self, operation: str) -> None:
        actual, expected = urlparse(operation), urlparse(self.endpoint)
        if actual.scheme != "https" or actual.netloc != expected.netloc or not actual.path.startswith("/documentintelligence/"):
            raise ValueError("Document operation URL is outside the configured service")

    def poll(self, operation: str) -> dict[str, Any]:
        self._validate_operation(operation)
        response = self.http.get(operation, headers=self._headers(), timeout=45, allow_redirects=False)
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self.http.close()


def read_layout(
    reader: DocumentReader, blobs: Blobs, content: bytes, *, operation_path: str, result_path: str,
) -> dict[str, Any] | None:
    """Return a cached/completed layout, or None while a persisted operation is pending."""
    if blobs.exists(result_path):
        return get_json(blobs, result_path)
    if not blobs.exists(operation_path):
        put_json(blobs, operation_path, {"url": reader.start(content)}, immutable=True)
        return None
    operation = get_json(blobs, operation_path)["url"]
    try:
        response = reader.poll(operation)
    except requests.HTTPError as error:
        if error.response is None or error.response.status_code not in (404, 410):
            raise
        log.warning("Expired document operation is being resubmitted")
        put_json(blobs, operation_path, {"url": reader.start(content)})
        return None
    if response.get("status") in {"notStarted", "running"}:
        return None
    if response.get("status") != "succeeded":
        raise DocumentAnalysisFailed("Document analysis did not succeed")
    result = response["analyzeResult"]
    put_json(blobs, result_path, result, immutable=True)
    return result