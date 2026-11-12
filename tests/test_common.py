import ast
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from common.blobs import FileBlobs, get_json, put_json
from common.exceptions import Conflict
from common.ocr import DocumentAnalysisFailed, DocumentReader, read_layout
from common.review_client import request_api
from common.store import CosmosStore, SqliteStore, Write


@pytest.mark.parametrize("host_setting", [None, "WEBSITE_SITE_NAME", "CONTAINER_APP_NAME"])
def test_credentials_pin_managed_identity_on_azure_hosts(monkeypatch, host_setting):
    from common import azure

    for name in ("WEBSITE_SITE_NAME", "CONTAINER_APP_NAME"):
        monkeypatch.delenv(name, raising=False)
    if host_setting:
        monkeypatch.setenv(host_setting, "synthetic-host")
    managed, developer = Mock(), Mock()
    monkeypatch.setattr(azure, "ManagedIdentityCredential", managed)
    monkeypatch.setattr(azure, "DefaultAzureCredential", developer)
    credential = azure.create_credential("synthetic-managed-client-id")
    if host_setting:
        assert credential is managed.return_value
        managed.assert_called_once_with(client_id="synthetic-managed-client-id")
        developer.assert_not_called()
    else:
        assert credential is developer.return_value
        developer.assert_called_once_with(managed_identity_client_id="synthetic-managed-client-id")
        managed.assert_not_called()


def test_shared_and_claims_packages_do_not_import_the_fnol_workflow():
    root = Path(__file__).resolve().parents[1]
    packages = (
        (root / "src/backend/common", {"email_intake", "claim_assessment", "streamlit", "langgraph", "deepagents", "langchain_openai"}),
        (root / "src/claims/claim_assessment", {"email_intake"}),
    )
    for package, forbidden in packages:
        for path in package.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    imports = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    imports = [node.module or ""]
                else:
                    continue
                assert not any(name.split(".")[0] in forbidden for name in imports), str(path)


def test_persistence_keeps_batches_in_the_selected_container_and_rolls_back_conflicts(tmp_path):
    with closing(SqliteStore(tmp_path / "shared.sqlite3", batch_container="shared-records")) as store:
        original = {"id": "existing", "caseId": "partition", "kind": "test"}
        store.create("shared-records", "partition", original)
        record = store.get("shared-records", "partition", "existing")
        created = {"id": "created", "caseId": "partition", "kind": "test"}
        with pytest.raises(Conflict):
            store.batch("partition", [Write(created), Write(original, "stale-etag")])
        assert store.get("shared-records", "partition", "created") is None
        assert store.get("shared-records", "partition", "existing") == record
        store.batch("partition", [Write(created), Write({**original, "updated": True}, record.etag)])
        assert store.get("shared-records", "partition", "existing").body["updated"] is True
        assert store.get("shared-records", "partition", "created").body == created
        assert store.get("case-data", "partition", "created") is None
        with pytest.raises(ValueError, match="100 operations"):
            store.batch("partition", [Write(created)] * 101)


def test_cosmos_batches_and_point_writes_keep_partition_and_etag_controls(monkeypatch):
    from azure.core import MatchConditions

    client = Mock()
    monkeypatch.setattr("azure.cosmos.CosmosClient", lambda *args, **kwargs: client)
    with closing(CosmosStore("https://synthetic.documents.azure.com", "synthetic", Mock(), batch_container="claim-runs")) as store:
        body = {"id": "record", "caseId": "claim"}
        store.replace("claim-runs", "claim", body, "expected-etag")
        container = client.get_database_client.return_value.get_container_client.return_value
        container.replace_item.assert_called_once_with(
            "record", body, etag="expected-etag", match_condition=MatchConditions.IfNotModified,
        )
        store.batch("claim", [Write(body), Write(body, "expected-etag")])
        client.get_database_client.return_value.get_container_client.assert_called_with("claim-runs")
        container.execute_item_batch.assert_called_once_with([
            ("create", (body,), {}), ("replace", ("record", body), {"if_match_etag": "expected-etag"}),
        ], partition_key="claim")
        with pytest.raises(ValueError, match="100 operations"):
            store.batch("claim", [Write(body)] * 101)
        assert container.execute_item_batch.call_count == 1
    client.close.assert_called_once()


def test_file_blobs_enforce_immutability_and_path_containment(tmp_path):
    blobs = FileBlobs(tmp_path / "evidence")
    blobs.put("document.txt", b"original", "text/plain", immutable=True)
    blobs.put("document.txt", b"original", "text/plain", immutable=True)
    with pytest.raises(Conflict):
        blobs.put("document.txt", b"changed", "text/plain", immutable=True)
    assert blobs.get("document.txt") == b"original"
    with pytest.raises(ValueError, match="inside the evidence directory"):
        blobs.put("../outside.txt", b"invalid", "text/plain")


@pytest.mark.parametrize("use_key", [True, False])
def test_document_reader_preserves_authentication_and_bounded_requests(monkeypatch, use_key):
    operation = "https://synthetic.cognitiveservices.azure.com/documentintelligence/operations/synthetic"
    response = Mock(headers={"Operation-Location": operation})
    response.json.return_value = {"status": "succeeded", "analyzeResult": {"content": "Synthetic evidence"}}
    session = Mock()
    session.post.return_value = session.get.return_value = response
    monkeypatch.setattr("common.ocr.requests.Session", lambda: session)
    credential = Mock()
    credential.get_token.return_value = SimpleNamespace(token="synthetic-identity-token")
    reader = DocumentReader(
        "https://synthetic.cognitiveservices.azure.com/", credential,
        key="synthetic-not-a-credential" if use_key else "",
    )
    assert reader.start(b"synthetic document") == operation
    assert reader.poll(operation)["status"] == "succeeded"
    expected_headers = (
        {"Ocp-Apim-Subscription-Key": "synthetic-not-a-credential"}
        if use_key else {"Authorization": "Bearer synthetic-identity-token"}
    )
    assert session.post.call_args.kwargs["headers"] == {
        **expected_headers, "Content-Type": "application/octet-stream",
    }
    for request in (session.post, session.get):
        assert request.call_args.kwargs["timeout"] == 45
        assert request.call_args.kwargs["allow_redirects"] is False
    if use_key:
        credential.get_token.assert_not_called()
    else:
        credential.get_token.assert_called_with("https://cognitiveservices.azure.com/.default")
    reader.close()
    session.close.assert_called_once()


@pytest.mark.parametrize("operation", [
    "http://synthetic.cognitiveservices.azure.com/documentintelligence/operations/synthetic",
    "https://other.invalid/documentintelligence/operations/synthetic",
    "https://synthetic.cognitiveservices.azure.com/untrusted/synthetic",
])
def test_document_reader_rejects_foreign_operations_before_sending_credentials(monkeypatch, operation):
    session = Mock()
    monkeypatch.setattr("common.ocr.requests.Session", lambda: session)
    reader = DocumentReader("https://synthetic.cognitiveservices.azure.com", key="synthetic-not-a-credential")
    with pytest.raises(ValueError, match="outside the configured service"):
        reader.poll(operation)
    session.get.assert_not_called()


def test_cached_layout_persists_polling_and_reuses_the_completed_result(tmp_path):
    blobs = FileBlobs(tmp_path)
    layout = {"content": "Synthetic layout", "pages": []}
    reader = Mock()
    reader.start.return_value = "synthetic-operation"
    reader.poll.side_effect = [{"status": "running"}, {"status": "succeeded", "analyzeResult": layout}]

    def read():
        return read_layout(reader, blobs, b"synthetic", operation_path="operation.json", result_path="layout.json")

    assert read() is None
    assert get_json(blobs, "operation.json") == {"url": "synthetic-operation"}
    assert read() is None
    assert read() == layout
    assert read() == layout
    reader.start.assert_called_once_with(b"synthetic")
    assert reader.poll.call_count == 2
    with pytest.raises(Conflict):
        put_json(blobs, "layout.json", {"content": "tampered"}, immutable=True)


@pytest.mark.parametrize("status", [404, 410, 429])
def test_cached_layout_only_resubmits_expired_operations(tmp_path, status):
    blobs = FileBlobs(tmp_path)
    put_json(blobs, "operation.json", {"url": "expired-operation"}, immutable=True)
    reader = Mock()
    reader.start.return_value = "new-operation"
    response = requests.Response()
    response.status_code = status
    reader.poll.side_effect = requests.HTTPError(response=response)
    if status == 429:
        with pytest.raises(requests.HTTPError):
            read_layout(reader, blobs, b"synthetic", operation_path="operation.json", result_path="layout.json")
        reader.start.assert_not_called()
    else:
        assert read_layout(reader, blobs, b"synthetic", operation_path="operation.json", result_path="layout.json") is None
        reader.start.assert_called_once_with(b"synthetic")
        assert get_json(blobs, "operation.json") == {"url": "new-operation"}


def test_failed_layout_is_not_cached_as_success(tmp_path):
    blobs = FileBlobs(tmp_path)
    put_json(blobs, "operation.json", {"url": "failed-operation"})
    reader = Mock()
    reader.poll.return_value = {"status": "failed"}
    with pytest.raises(DocumentAnalysisFailed):
        read_layout(reader, blobs, b"synthetic", operation_path="operation.json", result_path="layout.json")
    assert not blobs.exists("layout.json")


@pytest.mark.parametrize("api_url", ["https://api.example.invalid", "http://127.0.0.1:8000", "http://[::1]:8000"])
def test_review_client_scopes_tokens_and_encodes_pagination(monkeypatch, api_url):
    request = Mock(return_value=Mock(status_code=200))
    monkeypatch.setattr("common.review_client.requests.request", request)
    params = {"limit": "50", "after": "cursor&status=ready"}
    response = request_api("GET", api_url, "/runs", token="synthetic-token", params=params)
    assert response is request.return_value
    request.assert_called_once_with(
        "GET", f"{api_url}/runs", json=None, params=params,
        headers={"Authorization": "Bearer synthetic-token"}, timeout=30, allow_redirects=False,
    )
    response.raise_for_status.assert_called_once()


@pytest.mark.parametrize("api_url,path", [
    ("http://remote.example.invalid", "/runs"),
    ("https://user:password@example.invalid", "/runs"),
    ("https://api.example.invalid?redirect=other", "/runs"),
    ("https://api.example.invalid#fragment", "/runs"),
    ("https://api.example.invalid", "//other.invalid/runs"),
    ("https://api.example.invalid", "https://other.invalid/runs"),
    ("https://api.example.invalid", "/\\other.invalid/runs"),
])
def test_review_client_rejects_unsafe_urls_before_sending_tokens(monkeypatch, api_url, path):
    request = Mock()
    monkeypatch.setattr("common.review_client.requests.request", request)
    with pytest.raises(ValueError):
        request_api("GET", api_url, path, token="synthetic-token")
    request.assert_not_called()


def test_review_client_refuses_redirects_and_does_not_retry_writes(monkeypatch):
    response = Mock(status_code=307)
    request = Mock(return_value=response)
    monkeypatch.setattr("common.review_client.requests.request", request)
    with pytest.raises(requests.HTTPError, match="redirects are not permitted"):
        request_api("POST", "https://api.example.invalid", "/reviews", {"event_id": "synthetic"}, token="synthetic-token")
    assert request.call_count == 1