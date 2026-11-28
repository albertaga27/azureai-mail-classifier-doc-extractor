import json
import os
from pathlib import Path
import subprocess
import sys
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
        "CLAIMS_DESK_ENABLED": "false",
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
        "enableFullSolution": {"value": "${CLAIMS_DESK_ENABLED=true}"},
        "claimsApiClientId": {"value": "${CLAIMS_API_CLIENT_ID=}"},
        "portalClientId": {"value": "${PORTAL_OIDC_CLIENT_ID=}"},
        "staticWebLocation": {"value": "${AZURE_STATIC_WEB_LOCATION=westeurope}"},
        "claimsEngineImage": {"value": "${SERVICE_CLAIMSENGINE_IMAGE_NAME=}"},
        "portalApiImage": {"value": "${SERVICE_PORTALAPI_IMAGE_NAME=}"},
        "portalSecretsReady": {"value": "${PORTAL_SECRETS_READY=false}"},
        "syntheticSeedPayload": {"value": "${CLAIMS_SEED_PAYLOAD=}"},
        "functionPackageChunks": {"value": [f"${{FUNCTION_PACKAGE_CHUNK_{index}=}}" for index in range(32)]},
        "chatModelName": {"value": "${EMAIL_INTAKE_CHAT_MODEL_NAME=gpt-6-luna}"},
        "chatModelVersion": {"value": "${EMAIL_INTAKE_CHAT_MODEL_VERSION=2026-09-22}"},
        "chatModelSku": {"value": "${EMAIL_INTAKE_CHAT_MODEL_SKU=DataZoneStandard}"},
    }


def test_standalone_bicep_parameters_cannot_shadow_the_azd_environment_mapping():
    assert not (ROOT / "infra/main.bicepparam").exists()
    assert (ROOT / "infra/private.bicepparam").is_file()


TENANT_ID = "00000000-0000-0000-0000-000000000001"


@pytest.fixture
def stub_az(tmp_path):
    log = tmp_path / "az.log"
    stub = tmp_path / "az"
    # Records every call and reports SIGNED_IN_TENANT as the `az account show` tenant.
    stub.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\necho "$SIGNED_IN_TENANT"\n')
    stub.chmod(0o755)
    environment = {name: value for name, value in os.environ.items() if name != "AZURE_TENANT_ID"}
    environment["PATH"] = f"{tmp_path}{os.pathsep}{environment['PATH']}"
    return environment, log


def register_api(environment, *arguments):
    return subprocess.run(
        ["sh", str(ROOT / "scripts/create-api-app-registration.sh"), *arguments],
        env=environment, capture_output=True, text=True,
    )


def test_api_registration_refuses_a_different_signed_in_tenant(stub_az):
    environment, log = stub_az
    environment["SIGNED_IN_TENANT"] = str(uuid.uuid4())
    result = register_api(environment, "--tenant-id", TENANT_ID)
    assert result.returncode != 0
    assert f"az login --tenant {TENANT_ID}" in result.stderr
    assert log.read_text().splitlines() == ["account show --query tenantId -o tsv"]


@pytest.mark.parametrize("arguments", [
    (),
    ("--tenant-id", "replace-this-value"),
    ("--tenant-id", TENANT_ID, "--caller-app-id", "replace-this-value"),
    ("--tenant-id", TENANT_ID, "--display-name", "x' or displayName ne 'y"),
], ids=["missing-tenant", "placeholder-tenant", "placeholder-caller", "filter-injection"])
def test_api_registration_rejects_unsafe_input_before_calling_azure(stub_az, arguments):
    environment, log = stub_az
    result = register_api(environment, *arguments)
    assert result.returncode != 0
    assert "create-api-app-registration:" in result.stderr
    assert not log.exists()


def test_fnol_deployment_excludes_all_local_settings_variants():
    ignore = (ROOT / "src/backend/.funcignore").read_text().splitlines()
    assert "local.settings*.json" in ignore


def test_claims_azd_staging_is_allowlisted_repeatable_and_includes_shared_code(tmp_path):
    output = tmp_path / ".azd-package/intake"
    command = [sys.executable, str(ROOT / "src/claims/claim_assessment/package.py"), "--stage", str(output)]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    files = {path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file()}
    assert {"function_app.py", "host.json", "requirements.txt", "common/azure.py", "claim_assessment/api.py"} <= files
    assert all(name.startswith(("common/", "claim_assessment/")) or name in {
        "function_app.py", "host.json", "requirements.txt", ".funcignore", ".claims-stage",
    } for name in files)
    assert not any("email_intake" in name or "fixture" in name or "local.settings" in name for name in files)
    assert (output / "common/azure.py").read_bytes() == (ROOT / "src/backend/common/azure.py").read_bytes()
    (output / "stale.py").write_text("stale = True\n")
    assert subprocess.run(command, capture_output=True, text=True).returncode == 0
    assert not (output / "stale.py").exists()


def test_claims_azd_staging_never_overwrites_an_unmarked_directory(tmp_path):
    output = tmp_path / ".azd-package/simulator"
    output.mkdir(parents=True)
    preserved = output / "user-file.txt"
    preserved.write_text("preserve this file\n")
    result = subprocess.run(
        [sys.executable, str(ROOT / "src/claims/claim_assessment/package.py"), "--stage", str(output)],
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "unmarked" in result.stderr
    assert preserved.read_text() == "preserve this file\n"


def test_full_solution_guard_requires_private_apis_and_the_real_portal_client(azd_environment):
    environment = {
        **azd_environment, "CLAIMS_DESK_ENABLED": "true", "EMAIL_INTAKE_PUBLIC_API_ENABLED": "false",
        "CLAIMS_API_CLIENT_ID": str(uuid.uuid4()),
        "PORTAL_OIDC_CLIENT_ID": azd_environment["EMAIL_INTAKE_REVIEW_CLIENT_ID"],
    }
    assert guard(environment).returncode == 0
    environment["EMAIL_INTAKE_PUBLIC_API_ENABLED"] = "true"
    assert guard(environment).returncode != 0
    environment["EMAIL_INTAKE_PUBLIC_API_ENABLED"] = "false"
    environment["PORTAL_OIDC_CLIENT_ID"] = str(uuid.uuid4())
    assert guard(environment).returncode != 0
    environment.pop("CLAIMS_API_CLIENT_ID")
    assert guard(environment).returncode != 0
