from dataclasses import replace
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from email_intake.config import Settings
from email_intake.models import Case, Candidate, Citation, EvidenceDocument
from email_intake.providers import FixtureAnalyzer, OpenAIAnalyzer
from email_intake.rules import validate_case
from conftest import FIELDS


@pytest.mark.parametrize("fail_startup", [True, False])
def test_fnol_resources_release_connections_on_close_or_partial_startup(monkeypatch, tmp_path, fail_startup):
    from email_intake import resources as module

    store = module.SqliteStore(tmp_path / "cases.sqlite3")
    monkeypatch.setattr(module, "SqliteStore", lambda path: store)
    session = Mock()
    monkeypatch.setattr("common.ocr.requests.Session", lambda: session)
    settings = replace(Settings(), data_dir=tmp_path)
    if fail_startup:
        monkeypatch.setattr(module, "Processor", Mock(side_effect=RuntimeError("synthetic startup failure")))
        with pytest.raises(RuntimeError, match="synthetic startup failure"):
            module.build_resources(settings)
    else:
        module.build_resources(settings).close()
    session.close.assert_called_once()
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        store.connection.execute("SELECT 1")


def test_email_intake_environment_names_and_defaults(monkeypatch, tmp_path):
    for name in tuple(os.environ):
        if name.startswith("EMAIL_INTAKE_") or name in {"COSMOS_DATABASE", "MAILBOX_ENABLED", "WEBSITE_SITE_NAME"}:
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    defaults = Settings.from_env()
    assert defaults.mode == "local"
    assert defaults.data_dir == tmp_path / ".email-intake-data"
    assert Settings().data_dir == Path(".email-intake-data")
    assert defaults.cosmos_database == Settings().cosmos_database == "email-intake"
    values = {
        "EMAIL_INTAKE_MODE": "local",
        "EMAIL_INTAKE_DATA_DIR": str(tmp_path / "custom-evidence"),
        "EMAIL_INTAKE_SYNTHETIC_ONLY": "true",
        "EMAIL_INTAKE_LOCAL_DURABLE": "true",
        "EMAIL_INTAKE_LOCAL_API_TOKEN": "synthetic-test-token-not-a-real-credential",
        "EMAIL_INTAKE_STORAGE_ACCOUNT": "syntheticevidence",
        "EMAIL_INTAKE_EVIDENCE_CONTAINER": "synthetic-evidence",
        "EMAIL_INTAKE_STORAGE_CONNECTION": "UseDevelopmentStorage=true",
        "EMAIL_INTAKE_WORK_QUEUE": "synthetic-work",
        "EMAIL_INTAKE_SCAN_REQUIRED": "true",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    configured = Settings.from_env()
    assert configured.mode == "local" and configured.synthetic_only and configured.local_durable
    assert configured.data_dir == tmp_path / "custom-evidence"
    assert configured.local_api_token == values["EMAIL_INTAKE_LOCAL_API_TOKEN"]
    assert configured.evidence_account == "syntheticevidence"
    assert configured.evidence_container == "synthetic-evidence"
    assert configured.evidence_connection == "UseDevelopmentStorage=true"
    assert configured.work_queue == "synthetic-work" and configured.scan_required
    monkeypatch.setenv("COSMOS_DATABASE", "custom-email-intake")
    assert Settings.from_env().cosmos_database == "custom-email-intake"


def test_invalid_mode_reports_the_email_intake_setting():
    with pytest.raises(ValueError, match="EMAIL_INTAKE_MODE must be local or azure"):
        replace(Settings(), mode="invalid").validate()


def test_local_functions_settings_match_the_email_intake_runtime():
    backend = Path(__file__).resolve().parents[1] / "src/backend"
    host = json.loads((backend / "host.json").read_text())
    values = json.loads((backend / "local.settings.example.json").read_text())["Values"]
    assert host["extensions"]["durableTask"]["hubName"] == "%EMAIL_INTAKE_TASK_HUB%"
    assert re.fullmatch(r"[A-Za-z][A-Za-z0-9]{2,44}", values["EMAIL_INTAKE_TASK_HUB"])
    assert values["EMAIL_INTAKE_WORK_QUEUE"] == Settings().work_queue
    assert values["EMAIL_INTAKE_MODE"] == Settings().mode
    assert values["EMAIL_INTAKE_SYNTHETIC_ONLY"] == "true"


def test_hallucinated_or_ambiguous_citations_block_readiness():
    text = "case_type: OD Repair\n" + "\n".join(f"{name}: {value}" for name, value in FIELDS.items())
    documents = [EvidenceDocument(document_id="doc", message_key="mail", filename="demo", text=text)]
    analysis = FixtureAnalyzer().analyze(documents)
    analysis.fields.policy_reference = [Candidate(
        value="NOT-IN-SOURCE", confidence=1, evidence=[Citation(document_id="doc", quote="case_type: OD Repair")],
    )]
    case = Case(id="case", caseId="case", evidence_version=1, documents_confirmed_revision=1)
    _, _, issues, status = validate_case(case, analysis, documents, [])
    assert any(issue.code == "invalid_evidence" for issue in issues)
    assert status != "ready_for_handoff"


def test_mailbox_cannot_enable_without_cutover_and_scan_controls():
    with pytest.raises(ValueError, match="requires Azure mode"):
        replace(Settings(), mailbox_enabled=True).validate()
    with pytest.raises(ValueError, match="explicit MAILBOX_CUTOVER"):
        replace(
            Settings(), mode="azure", mailbox_enabled=True, synthetic_only=False,
            scan_required=True, mailbox="claims@synthetic.invalid",
        ).validate()


def test_functions_are_discovered_together(monkeypatch):
    monkeypatch.setenv("EMAIL_INTAKE_MODE", "local")
    import function_app

    names = {function.get_function_name() for function in function_app.app.get_functions()}
    assert {
        "http_api", "mailbox_poll", "reconcile_pending", "case_dispatch", "case_lifecycle",
        "prepare_session", "read_evidence", "analyze_evidence", "finish_session", "record_failure",
    } <= names


@pytest.mark.parametrize("reasoning_effort", ["none", "low", ""])
@pytest.mark.parametrize("use_key", [True, False])
def test_fnol_model_uses_v1_structured_outputs_and_reasoning_compatible_parameters(monkeypatch, reasoning_effort, use_key):
    import openai
    from azure.core.credentials import AccessToken

    documents = [EvidenceDocument(
        document_id="synthetic-report", message_key="synthetic-mail", filename="report.txt",
        text="case_type: OD Repair\npolicy_reference: DEMO-MOTOR-100",
    )]
    expected = FixtureAnalyzer().analyze(documents)
    captured = {}
    original_client = openai.OpenAI

    def respond(request):
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        captured["authorization"] = request.headers["authorization"]
        return httpx.Response(200, json={
            "id": "chatcmpl-synthetic", "object": "chat.completion", "created": 1, "model": "gpt-6-luna",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": expected.model_dump_json(), "refusal": None,
            }}],
        })

    def client(**kwargs):
        return original_client(**kwargs, http_client=httpx.Client(transport=httpx.MockTransport(respond)))

    monkeypatch.setattr(openai, "OpenAI", client)
    settings = replace(
        Settings(), openai_endpoint="https://synthetic.openai.azure.com/",
        openai_key="synthetic-not-a-credential" if use_key else "",
        openai_reasoning_effort=reasoning_effort,
    )
    scopes_used = []

    def get_token(*scopes, **kwargs):
        scopes_used.extend(scopes)
        return AccessToken("synthetic-identity-token", int(time.time()) + 3600)

    analyzer = OpenAIAnalyzer(settings, SimpleNamespace(get_token=get_token))
    try:
        assert analyzer.analyze(documents) == expected
    finally:
        analyzer.client.close()
    assert captured["url"] == "https://synthetic.openai.azure.com/openai/v1/chat/completions"
    assert captured["authorization"] == f"Bearer {'synthetic-not-a-credential' if use_key else 'synthetic-identity-token'}"
    if not use_key:
        assert scopes_used == ["https://cognitiveservices.azure.com/.default"]
    body = captured["body"]
    assert body["model"] == "gpt-6-luna"
    assert body["max_completion_tokens"] == 7000
    assert not {"temperature", "top_p", "max_tokens"}.intersection(body)
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body.get("reasoning_effort") == (reasoning_effort or None)


def test_new_fnol_model_defaults_and_reasoning_override(monkeypatch):
    monkeypatch.delenv("AZURE_OPENAI_DEPLOYMENT_NAME", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_REASONING_EFFORT", raising=False)
    assert Settings.from_env().openai_deployment == Settings().openai_deployment == "gpt-6-luna"
    assert Settings.from_env().openai_reasoning_effort == "none"
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT_NAME", "approved-custom-deployment")
    monkeypatch.setenv("AZURE_OPENAI_REASONING_EFFORT", "low")
    assert Settings.from_env().openai_deployment == "approved-custom-deployment"
    assert Settings.from_env().openai_reasoning_effort == "low"
    monkeypatch.setenv("AZURE_OPENAI_REASONING_EFFORT", "unsupported")
    with pytest.raises(ValueError, match="AZURE_OPENAI_REASONING_EFFORT"):
        Settings.from_env()
