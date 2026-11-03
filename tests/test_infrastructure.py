import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from email_intake.config import Settings
from email_intake.store import CASE_DATA, INTAKE_INDEX


ROOT = Path(__file__).resolve().parents[1]


def resources(template):
    values = template["resources"]
    return list(values.values()) if isinstance(values, dict) else values


def resource(template, kind):
    return next(item for item in resources(template) if item["type"].casefold() == kind.casefold())


@pytest.fixture(scope="module")
def compiled(tmp_path_factory):
    cli = shutil.which("az")
    if cli is None:
        pytest.skip("Azure CLI/Bicep is required for compiled infrastructure contract tests")
    output = tmp_path_factory.mktemp("bicep") / "main.json"
    result = subprocess.run(
        [cli, "bicep", "build", "--file", str(ROOT / "infra/main.bicep"), "--outfile", str(output)],
        capture_output=True, text=True, check=True,
    )
    assert "Warning BCP" not in result.stderr, result.stderr
    assert "Warning no-" not in result.stderr, result.stderr
    parent = json.loads(output.read_text())
    foundation = resource(parent, "Microsoft.Resources/deployments")["properties"]["template"]
    return parent, foundation


def test_approved_scope_and_no_deploy_defaults(compiled):
    parent, foundation = compiled
    assert parent["parameters"]["resourceGroupName"]["defaultValue"] == "rg-fnol-intake-dev"
    assert parent["parameters"]["location"]["defaultValue"] == "swedencentral"
    assert parent["parameters"]["apiClientId"]["defaultValue"] == ""
    assert parent["parameters"]["apiAllowedClientIds"]["defaultValue"] == []
    assert parent["parameters"]["enablePublicApiForTesting"]["defaultValue"] is False
    assert parent["parameters"]["environmentName"]["defaultValue"] == "dev"
    assert parent["variables"]["tags"]["azd-env-name"] == "[parameters('environmentName')]"
    assert parent["parameters"]["enableMalwareScanning"]["defaultValue"] is False


def test_both_storage_accounts_are_keyless_private_and_deny_public_networks(compiled):
    _, foundation = compiled
    assert len(foundation["variables"]["storageNames"]) == 2
    storage = resource(foundation, "Microsoft.Storage/storageAccounts")
    properties = storage["properties"]
    assert properties["publicNetworkAccess"] == "Disabled"
    assert properties["networkAcls"]["defaultAction"] == "Deny"
    assert properties["allowSharedKeyAccess"] is False
    assert properties["allowBlobPublicAccess"] is False
    assert properties["supportsHttpsTrafficOnly"] is True
    assert properties["minimumTlsVersion"] == "TLS1_2"
    assert properties["encryption"]["requireInfrastructureEncryption"] is True


def test_case_database_and_partition_keys_match_application(compiled):
    _, foundation = compiled
    database = resource(foundation, "Microsoft.DocumentDB/databaseAccounts/sqlDatabases")
    assert database["properties"]["resource"]["id"] == Settings().cosmos_database == "email-intake"
    cosmos = resource(foundation, "Microsoft.DocumentDB/databaseAccounts")["properties"]
    assert cosmos["publicNetworkAccess"] == "Disabled"
    assert cosmos["disableLocalAuth"] is True
    assert cosmos["disableKeyBasedMetadataWriteAccess"] is True
    assert cosmos["capabilities"] == [{"name": "EnableServerless"}]
    definitions = foundation["variables"]["containerDefinitions"]
    assert {item["name"]: item["partitionKey"] for item in definitions} == {
        CASE_DATA: "/caseId", INTAKE_INDEX: "/key",
    }


def test_authsettings_v2_and_parent_private_ingress_are_enforced(compiled):
    _, foundation = compiled
    app = resource(foundation, "Microsoft.Web/sites")
    assert app["properties"]["httpsOnly"] is True
    assert app["properties"]["publicNetworkAccess"] == (
        "[if(and(parameters('enablePublicApiForTesting'), variables('authConfigured')), 'Enabled', 'Disabled')]"
    )
    assert "azd-service-name" in app["tags"] and "'backend'" in app["tags"]
    auth = resource(foundation, "Microsoft.Web/sites/config")["properties"]
    assert auth["platform"]["enabled"] is True
    assert auth["globalValidation"] == {
        "requireAuthentication": True, "unauthenticatedClientAction": "Return401",
    }
    assert auth["httpSettings"]["requireHttps"] is True
    assert "authConfigured" in auth["identityProviders"]
    publishing = [
        item for item in resources(foundation)
        if item["type"] == "Microsoft.Web/sites/basicPublishingCredentialsPolicies"
    ]
    assert len(publishing) == 2
    assert all(item["properties"]["allow"] is False for item in publishing)


def test_azd_outputs_identify_the_backend_without_changing_private_defaults(compiled):
    parent, _ = compiled
    assert parent["outputs"]["AZURE_RESOURCE_GROUP"]["type"] == "string"
    assert parent["outputs"]["AZURE_FUNCTION_APP_NAME"]["type"] == "string"
    assert parent["outputs"]["EMAIL_INTAKE_API_URL"]["type"] == "string"
    assert parent["outputs"]["publicApiEnabled"]["type"] == "bool"


def test_flex_configuration_and_runtime_evidence_connections_stay_separate(compiled):
    _, foundation = compiled
    app = resource(foundation, "Microsoft.Web/sites")
    config = app["properties"]["functionAppConfig"]
    assert config["runtime"] == {"name": "python", "version": "3.13"}
    assert config["deployment"]["storage"]["authentication"]["type"] == "UserAssignedIdentity"
    assert "deployment-packages" in config["deployment"]["storage"]["value"]
    settings = {item["name"]: item["value"] for item in app["properties"]["siteConfig"]["appSettings"]}
    assert settings["MAILBOX_ENABLED"] == "false"
    assert settings["EMAIL_INTAKE_SYNTHETIC_ONLY"] == "true"
    assert settings["EMAIL_INTAKE_MODE"] == "azure"
    assert settings["EMAIL_INTAKE_WORK_QUEUE"] == Settings().work_queue
    assert settings["EMAIL_INTAKE_EVIDENCE_CONTAINER"] == Settings().evidence_container
    assert re.search(r"variables\('storageNames'\)\[1\]", settings["EMAIL_INTAKE_STORAGE_ACCOUNT"])
    assert "EMAIL_INTAKE_TASK_HUB" in settings
    assert "EMAIL_INTAKE_SCAN_REQUIRED" in settings
    for name in ("blob", "queue", "table"):
        expression = settings[f"AzureWebJobsStorage__{name}ServiceUri"]
        assert re.search(r"variables\('storageNames'\)\[0\]", expression), expression
    assert re.search(r"variables\('storageNames'\)\[1\]", settings["EvidenceStorage__queueServiceUri"])
    assert settings["AzureWebJobsStorage__credential"] == "managedidentity"
    assert settings["EvidenceStorage__credential"] == "managedidentity"
    assert not {
        "AzureWebJobsStorage", "EvidenceStorage", "AZURE_OPENAI_API_KEY",
        "AZURE_DOCUMENT_INTELLIGENCE_KEY", "EMAIL_INTAKE_STORAGE_CONNECTION", "MICROSOFT_CLIENT_SECRET",
    }.intersection(settings)


def test_network_separates_private_endpoints_from_flex_integration(compiled):
    _, foundation = compiled
    network = resource(foundation, "Microsoft.Network/virtualNetworks")["properties"]
    subnets = {item["name"]: item["properties"] for item in network["subnets"]}
    assert set(subnets) == {"functions", "private-endpoints"}
    assert subnets["functions"]["delegations"][0]["properties"]["serviceName"] == "Microsoft.App/environments"
    assert "natGateway" in subnets["functions"]
    assert subnets["functions"]["addressPrefix"] != subnets["private-endpoints"]["addressPrefix"]
    assert subnets["private-endpoints"]["privateEndpointNetworkPolicies"] == "Enabled"
    links = foundation["variables"]["dataLinks"]
    assert {link["name"] for link in links} == {
        "runtime-blob", "runtime-queue", "runtime-table", "evidence-blob", "evidence-queue",
        "cosmos", "openai", "documents", "monitor",
    }
    assert all(link["zones"] for link in links)


def test_ai_and_telemetry_are_private_and_use_identity(compiled):
    _, foundation = compiled
    ai = resource(foundation, "Microsoft.CognitiveServices/accounts")
    assert ai["properties"]["publicNetworkAccess"] == "Disabled"
    assert ai["properties"]["disableLocalAuth"] is True
    assert ai["identity"]["type"] == "SystemAssigned"
    for kind in ("Microsoft.Insights/components", "Microsoft.OperationalInsights/workspaces"):
        properties = resource(foundation, kind)["properties"]
        assert properties["publicNetworkAccessForIngestion"] == "Disabled"
        assert properties["publicNetworkAccessForQuery"] == "Disabled"
    assert resource(foundation, "Microsoft.Insights/components")["properties"]["DisableLocalAuth"] is True
    access = resource(foundation, "Microsoft.Insights/privateLinkScopes")["properties"]["accessModeSettings"]
    assert access == {"queryAccessMode": "PrivateOnly", "ingestionAccessMode": "PrivateOnly"}
