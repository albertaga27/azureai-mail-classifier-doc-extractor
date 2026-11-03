from dataclasses import replace
import json
import os
from pathlib import Path
import re

import pytest

from email_intake.config import Settings
from email_intake.models import Case, Candidate, Citation, EvidenceDocument
from email_intake.providers import FixtureAnalyzer
from email_intake.rules import validate_case
from conftest import FIELDS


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
