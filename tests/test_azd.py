import json
import os
from pathlib import Path
import subprocess
import uuid

import pytest


ROOT = Path(__file__).resolve().parents[1]
GUID_SETTINGS = (
    "AZURE_SUBSCRIPTION_ID", "AZURE_TENANT_ID",
    "EMAIL_INTAKE_API_CLIENT_ID", "EMAIL_INTAKE_REVIEW_CLIENT_ID",
)


@pytest.fixture
def azd_environment():
    return {
        **os.environ,
        **{name: str(uuid.uuid4()) for name in GUID_SETTINGS},
        "AZURE_ENV_NAME": "synthetic-cloud-test",
        "AZURE_LOCATION": "swedencentral",
        "AZURE_RESOURCE_GROUP": "rg-synthetic-cloud-test",
        "EMAIL_INTAKE_PUBLIC_API_ENABLED": "true",
    }


def guard(environment):
    return subprocess.run(
        ["sh", str(ROOT / "scripts/azd-preprovision.sh")],
        env=environment, capture_output=True, text=True,
    )


@pytest.mark.parametrize("public_api", [None, "false", "true"])
def test_preprovision_accepts_explicit_authenticated_context(azd_environment, public_api):
    if public_api is None:
        azd_environment.pop("EMAIL_INTAKE_PUBLIC_API_ENABLED")
    else:
        azd_environment["EMAIL_INTAKE_PUBLIC_API_ENABLED"] = public_api
    result = guard(azd_environment)
    assert result.returncode == 0, result.stderr
    assert "mailbox intake remains disabled" in result.stdout
    assert all(azd_environment[name] not in result.stdout + result.stderr for name in GUID_SETTINGS)


@pytest.mark.parametrize("name", [
    "AZURE_ENV_NAME", "AZURE_LOCATION", "AZURE_RESOURCE_GROUP", *GUID_SETTINGS,
])
def test_preprovision_rejects_missing_context_or_authentication(azd_environment, name):
    azd_environment.pop(name)
    result = guard(azd_environment)
    assert result.returncode != 0
    assert "azd preprovision:" in result.stderr


@pytest.mark.parametrize("name", GUID_SETTINGS)
def test_preprovision_rejects_placeholder_identifiers(azd_environment, name):
    azd_environment[name] = "replace-this-value"
    result = guard(azd_environment)
    assert result.returncode != 0
    assert name in result.stderr


@pytest.mark.parametrize("value", ["", "yes", "TRUE", "1"])
def test_preprovision_rejects_ambiguous_public_access_flags(azd_environment, value):
    azd_environment["EMAIL_INTAKE_PUBLIC_API_ENABLED"] = value
    result = guard(azd_environment)
    assert result.returncode != 0
    assert "EMAIL_INTAKE_PUBLIC_API_ENABLED must be true or false" in result.stderr


def test_azd_parameters_reference_environment_values_not_real_accounts():
    parameters = json.loads((ROOT / "infra/main.parameters.json").read_text())["parameters"]
    assert parameters == {
        "environmentName": {"value": "${AZURE_ENV_NAME}"},
        "resourceGroupName": {"value": "${AZURE_RESOURCE_GROUP}"},
        "location": {"value": "${AZURE_LOCATION}"},
        "apiClientId": {"value": "${EMAIL_INTAKE_API_CLIENT_ID}"},
        "apiAllowedClientIds": {"value": ["${EMAIL_INTAKE_REVIEW_CLIENT_ID}"]},
        "enablePublicApiForTesting": {"value": "${EMAIL_INTAKE_PUBLIC_API_ENABLED=false}"},
    }


def test_standalone_bicep_parameters_cannot_shadow_the_azd_environment_mapping():
    assert not (ROOT / "infra/main.bicepparam").exists()
    assert (ROOT / "infra/private.bicepparam").is_file()
