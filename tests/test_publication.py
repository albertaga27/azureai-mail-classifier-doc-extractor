from pathlib import Path
import re
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
CONTACT_DOMAIN = re.compile(r"[\w.+-]+@([\w.-]+\.[A-Za-z]{2,})")


def test_gitignore_excludes_private_artifacts_but_keeps_examples_and_fixtures(tmp_path):
    (tmp_path / ".gitignore").write_text((ROOT / ".gitignore").read_text())
    subprocess.run(
        ["git", "-c", "init.defaultBranch=main", "init", "--quiet", str(tmp_path)],
        capture_output=True, text=True, check=True,
    )
    private = {
        ".env", ".env.local", ".env.production", "src/backend/.env.local",
        ".azure/config.json", ".azure/email-intake-dev/.env",
        ".azure/email-intake-dev/provision-preview.json",
        ".streamlit/secrets.toml", "src/review/.streamlit/secrets.toml",
        "src/backend/local.settings.json", "src/backend/local.settings.production.json",
        "src/backend/.python_packages/package-metadata.json",
        ".venv/pyvenv.cfg", "src/backend/.venv/pyvenv.cfg",
        ".email-intake-data/evidence/raw/original.eml", "results/local_processing.json",
        "cases.sqlite", "cases.sqlite-journal", "cases.sqlite3", "cases.sqlite3-wal",
        "cases.db", "cases.db-journal", "cases.db-wal", "cases.db-shm",
        "credentials.key", "credentials.pem", "credentials.pfx", "credentials.p12",
        "infra/private.local.bicepparam", "infra/main.local.parameters.json",
        "tests/fixtures/motor-repair.eml:OECustomProperty",
        "tests/fixtures/motor-repair.eml:Zone.Identifier",
    }
    publishable = {
        ".env.example", ".env.sample", ".env.template", "legacy/.env.sample",
        "src/review/.env.example", "src/review/.env.template", ".streamlit/config.toml",
        "src/backend/local.settings.example.json", "infra/private.bicepparam",
        "infra/main.parameters.json", "azure.yaml", "tests/fixtures/motor-repair.eml",
    }
    result = subprocess.run(
        [
            "git", "-C", str(tmp_path), "-c", "core.excludesFile=/dev/null",
            "check-ignore", "--no-index", "--stdin",
        ],
        input="\n".join(sorted(private | publishable)) + "\n",
        capture_output=True, text=True, check=True,
    )
    assert set(result.stdout.splitlines()) == private


@pytest.mark.parametrize("name", ["motor-repair.eml", "motor-repair-reply.eml", "motor-theft.eml"])
def test_insurance_fixture_contacts_use_reserved_domains(name):
    text = (ROOT / "tests/fixtures" / name).read_text()
    domains = CONTACT_DOMAIN.findall(text)
    assert domains
    assert all(domain.lower().endswith(".invalid") for domain in domains)


@pytest.mark.parametrize("name", ["test_classifier.py", "test_local_input.sh"])
def test_archived_test_driver_contacts_use_reserved_domains(name):
    domains = CONTACT_DOMAIN.findall((ROOT / "legacy" / name).read_text())
    assert domains and all(domain.lower().endswith(".invalid") for domain in domains)


@pytest.mark.parametrize("name", [
    "account_statement_two_portfolios.txt",
    "corporate_action_buy_instruction.txt",
    "dividend_payout_recap.txt",
])
def test_archived_examples_use_explicitly_synthetic_parties_and_accounts(name):
    text = (ROOT / "legacy/local_input" / name).read_text()
    assert text.startswith("SYNTHETIC FIXTURE - ")
    accounts = re.findall(r"(?:Client Account|Account Number):\s+(\S+)", text)
    assert accounts and all(account.startswith("DEMO-") for account in accounts)
    parties = re.findall(r"(?:Account Name|Account Holder|Relationship Manager):\s+([^\n]+)", text)
    assert parties and all("synthetic" in party.lower() for party in parties)
    domains = CONTACT_DOMAIN.findall(text)
    assert domains and all(domain.lower().endswith(".invalid") for domain in domains)
