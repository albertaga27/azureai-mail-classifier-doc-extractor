import ast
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


def test_fnol_infrastructure_excludes_claims_addon_resources(compiled):
    _, foundation = compiled
    types = {item["type"].casefold() for item in resources(foundation)}
    assert not types.intersection({
        "microsoft.app/containerapps", "microsoft.app/managedenvironments",
        "microsoft.servicebus/namespaces", "microsoft.servicebus/namespaces/queues",
    })
    apps = [item for item in resources(foundation) if item["type"].casefold() == "microsoft.web/sites"]
    assert len(apps) == 1
    settings = {item["name"] for item in apps[0]["properties"]["siteConfig"]["appSettings"]}
    assert not any(name.startswith("CLAIMS_") for name in settings)


def test_claims_data_is_separate_private_and_session_enabled(compiled):
    parent, _ = compiled
    assert parent["parameters"]["enableFullSolution"]["defaultValue"] is False
    deployment = next(item for item in resources(parent) if item["name"] == "claims-data")
    claims = deployment["properties"]["template"]
    assert len(claims["variables"]["storageNames"]) == 3
    assert claims["variables"]["identityRoles"] == ["intake", "simulator", "engine"]
    storage = resource(claims, "Microsoft.Storage/storageAccounts")["properties"]
    assert storage["publicNetworkAccess"] == "Disabled"
    assert storage["allowSharedKeyAccess"] is False
    assert storage["allowBlobPublicAccess"] is False
    assert resource(claims, "Microsoft.DocumentDB/databaseAccounts/sqlDatabases")["properties"]["resource"]["id"] == "claims-assessment"
    assert {item["name"]: item["partitionKey"] for item in claims["variables"]["containerDefinitions"]} == {
        "claim-runs": "/caseId", "graph-checkpoints": "/partition_key",
    }
    bus = resource(claims, "Microsoft.ServiceBus/namespaces")
    assert bus["sku"] == {"name": "Premium", "tier": "Premium", "capacity": 1}
    assert bus["properties"]["disableLocalAuth"] is True
    assert bus["properties"]["publicNetworkAccess"] == "Disabled"
    queue = resource(claims, "Microsoft.ServiceBus/namespaces/queues")["properties"]
    assert queue["requiresSession"] is True
    assert queue["requiresDuplicateDetection"] is True
    assert queue["deadLetteringOnMessageExpiration"] is True
    assert queue["maxDeliveryCount"] == 10
    assert queue["maxMessageSizeInKilobytes"] == 1024
    assert {item["role"] for item in claims["variables"]["busGrants"]} == {
        "69a216fc-b8fb-44d8-bc22-1f3c2cd27a39", "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0",
    }
    scanning = resource(claims, "Microsoft.Security/defenderForStorageSettings")["properties"]
    assert scanning["overrideSubscriptionLevelSettings"] is True
    assert scanning["malwareScanning"]["onUpload"] == {"isEnabled": True, "capGBPerMonth": 10}


def test_claims_scan_verdict_access_is_read_only_and_evidence_scoped(compiled):
    parent, _ = compiled
    deployment = next(item for item in resources(parent) if item["name"] == "claims-data")
    claims = deployment["properties"]["template"]
    reader = resource(claims, "Microsoft.Authorization/roleDefinitions")["properties"]
    assert reader["type"] == "CustomRole"
    assert reader["assignableScopes"] == ["[resourceGroup().id]"]
    assert reader["permissions"] == [{
        "actions": [], "notActions": [],
        "dataActions": ["Microsoft.Storage/storageAccounts/blobServices/containers/blobs/tags/read"],
        "notDataActions": [],
    }]
    assignment = next(item for item in resources(claims) if "claims-scan-read" in item["name"])
    assert "'claim-evidence'" in assignment["scope"] and ")[0]" in assignment["scope"]
    assert "[2]" in assignment["properties"]["principalId"]
    assert "copy" not in assignment
    assert "claims-evidence-scan-reader" in assignment["properties"]["roleDefinitionId"]


@pytest.mark.parametrize("role", ["intake", "simulator"])
def test_claims_functions_use_private_independent_host_settings(compiled, role):
    parent, _ = compiled
    deployment = next(item for item in resources(parent) if item["name"] == f"claims-{role}")
    template = deployment["properties"]["template"]
    assert deployment["properties"]["parameters"]["role"]["value"] == role
    application = resource(template, "Microsoft.Web/sites")
    assert application["properties"]["publicNetworkAccess"] == "Disabled"
    assert application["properties"]["httpsOnly"] is True
    assert application["identity"]["type"] == "UserAssigned"
    assert application["properties"]["functionAppConfig"]["runtime"] == {"name": "python", "version": "3.13"}
    settings = {item["name"]: item["value"] for item in application["properties"]["siteConfig"]["appSettings"]}
    assert settings["CLAIMS_MODE"] == "azure"
    assert settings["CLAIMS_MODEL_MODE"] == "azure"
    assert settings["CLAIMS_SYNTHETIC_ONLY"] == "true"
    assert settings["CLAIMS_WORKER_ENABLED"] == "false"
    assert settings["CLAIMS_FUNCTION_ROLE"] == "[parameters('role')]"
    assert settings["CLAIMS_CLIENT_ID"] == settings["AZURE_CLIENT_ID"]
    assert settings["AzureWebJobsStorage__credential"] == "managedidentity"
    assert "EMAIL_INTAKE_TASK_HUB" not in settings
    auth = resource(template, "Microsoft.Web/sites/config")["properties"]
    assert auth["globalValidation"]["requireAuthentication"] is True
    assert auth["globalValidation"]["unauthenticatedClientAction"] == "Return401"


def test_static_portal_hosting_keeps_sessions_and_secrets_private(compiled):
    parent, _ = compiled
    deployment = next(item for item in resources(parent) if item["name"] == "portal-hosting")
    hosting = deployment["properties"]["template"]
    static = resource(hosting, "Microsoft.Web/staticSites")
    assert static["sku"] == {"name": "Standard", "tier": "Standard"}
    assert static["properties"]["provider"] == "Custom"
    assert static["properties"]["stagingEnvironmentPolicy"] == "Disabled"
    redis = resource(hosting, "Microsoft.Cache/redisEnterprise")
    assert redis["sku"]["name"] == "Balanced_B0"
    assert redis["properties"]["publicNetworkAccess"] == "Disabled"
    database = resource(hosting, "Microsoft.Cache/redisEnterprise/databases")["properties"]
    assert database["clientProtocol"] == "Encrypted"
    assert database["clusteringPolicy"] == "NoCluster"
    vault = resource(hosting, "Microsoft.KeyVault/vaults")["properties"]
    assert vault["publicNetworkAccess"] == "Disabled"
    assert vault["enablePurgeProtection"] is True
    assert vault["enableRbacAuthorization"] is True
    registry = resource(hosting, "Microsoft.ContainerRegistry/registries")["properties"]
    assert registry["adminUserEnabled"] is False
    assert registry["anonymousPullEnabled"] is False
    environment = resource(hosting, "Microsoft.App/managedEnvironments")["properties"]
    assert environment["workloadProfiles"] == [{"name": "Consumption", "workloadProfileType": "Consumption"}]
    assert environment["appLogsConfiguration"]["destination"] == "azure-monitor"
    assert environment["peerTrafficConfiguration"]["encryption"]["enabled"] is True


def test_container_services_preserve_internal_engine_and_static_link_boundary(compiled):
    parent, _ = compiled
    deployment = next(item for item in resources(parent) if item["name"] == "claims-containers")
    template = deployment["properties"]["template"]
    applications = [item for item in resources(template) if item["type"] == "Microsoft.App/containerApps"]
    engine = next(item for item in applications if "engineName" in item["name"])
    portal = next(item for item in applications if "portalName" in item["name"])
    assert engine["properties"]["configuration"]["ingress"]["external"] is False
    assert engine["properties"]["configuration"]["ingress"]["targetPort"] == 8080
    assert "gcr.io/distroless/nodejs24-debian13:nonroot@sha256:" in template["variables"]["bootstrapImage"]
    assert engine["properties"]["template"]["scale"] == {"minReplicas": 1, "maxReplicas": 1}
    settings = {item["name"]: item["value"] for item in template["variables"]["engineSettings"]}
    assert settings["CLAIMS_WORKER_ENABLED"] == "true"
    assert settings["CLAIMS_SYNTHETIC_ONLY"] == "true"
    assert settings["CLAIMS_CLIENT_ID"] == settings["AZURE_CLIENT_ID"]
    assert settings["AZURE_TOKEN_CREDENTIALS"] == "ManagedIdentityCredential"
    portal_settings = portal["properties"]["template"]["containers"][0]["env"]
    assert "createObject('name', 'PORTAL_SERVE_STATIC', 'value', 'false')" in portal_settings
    assert "createObject('name', 'PORTAL_AUTH_BASE_PATH', 'value', '/api/auth')" in portal_settings
    assert "createObject('name', 'PORTAL_AUTH_MODE', 'value', if(parameters('portalSecretsReady'), 'oidc', 'locked'))" in portal_settings
    assert "createObject('name', 'PORTAL_AUTH_APPROVED', 'value', if(parameters('portalSecretsReady'), 'true', 'false'))" in portal_settings
    assert "'PORTAL_OIDC_CLIENT_SECRET', 'secretRef', 'portal-oidc-secret'" in portal_settings
    assert parent["parameters"]["portalSecretsReady"]["defaultValue"] is False
    assert portal["properties"]["configuration"]["ingress"]["allowInsecure"] is False
    assert portal["properties"]["configuration"]["ingress"]["targetPort"] == 8080
    assert portal["properties"]["template"]["scale"] == {"minReplicas": 0, "maxReplicas": 2}
    auth = resource(template, "Microsoft.App/containerApps/authConfigs")["properties"]
    assert auth["platform"]["enabled"] is True
    assert auth["globalValidation"]["unauthenticatedClientAction"] == "Return401"
    assert auth["identityProviders"]["azureStaticWebApps"]["enabled"] is True
    assert resource(template, "Microsoft.Web/staticSites/linkedBackends")["properties"]["backendResourceId"]
    seed = resource(template, "Microsoft.App/jobs")["properties"]
    assert seed["configuration"]["triggerType"] == "Manual"
    assert seed["configuration"]["replicaRetryLimit"] == 0
    assert seed["template"]["containers"][0]["command"] == ["python", "-m", "claim_assessment.seed"]
    assert "ingress" not in seed["configuration"]


def test_fnol_package_has_no_dependency_on_claim_assessment():
    sources = [ROOT / "src/backend/function_app.py", *(ROOT / "src/backend/email_intake").glob("*.py")]
    for source in sources:
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.Import):
                assert all(alias.name.split(".")[0] != "claim_assessment" for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] != "claim_assessment"
    dependencies = (ROOT / "src/backend/requirements.txt").read_text().lower()
    assert not any(name in dependencies for name in ("langgraph", "deepagents", "langchain"))


def test_private_function_publisher_is_manual_and_resource_scoped(compiled):
    parent, _ = compiled
    deployment = next(item for item in resources(parent) if item["name"] == "private-function-publisher")
    template = deployment["properties"]["template"]
    assert "job-func-pub-" in resource(template, "Microsoft.App/jobs")["name"]
    assert len("job-func-pub-" + "x" * 13) <= 32
    publisher = resource(template, "Microsoft.App/jobs")["properties"]
    assert publisher["configuration"]["triggerType"] == "Manual"
    assert publisher["configuration"]["replicaRetryLimit"] == 0
    assert publisher["template"]["containers"][0]["command"] == ["python", "-m", "claim_assessment.publish_functions"]
    assert "ingress" not in publisher["configuration"]
    assignments = [item for item in resources(template) if item["type"] == "Microsoft.Authorization/roleAssignments"]
    assert len(assignments) == 2
    assert all("scope" in assignment for assignment in assignments)
    assert any("Microsoft.Web/sites" in assignment["scope"] for assignment in assignments)


def test_default_model_is_pinned_luna_with_eu_data_zone_processing(compiled):
    parent, foundation = compiled
    assert parent["parameters"]["chatModelName"]["defaultValue"] == "gpt-6-luna"
    assert parent["parameters"]["chatModelVersion"]["defaultValue"] == "2026-09-22"
    assert parent["parameters"]["chatModelSku"]["defaultValue"] == "DataZoneStandard"
    deployment = resource(foundation, "Microsoft.CognitiveServices/accounts/deployments")
    assert deployment["sku"]["name"] == "[parameters('chatModelSku')]"
    assert deployment["properties"]["model"] == {
        "format": "OpenAI", "name": "[parameters('chatModelName')]", "version": "[parameters('chatModelVersion')]",
    }
    assert deployment["properties"]["versionUpgradeOption"] == "NoAutoUpgrade"
    app = resource(foundation, "Microsoft.Web/sites")
    assert any("Microsoft.CognitiveServices/accounts/deployments" in dependency for dependency in app["dependsOn"])
    private = (ROOT / "infra/private.bicepparam").read_text()
    for parameter, value in (("chatModelName", "gpt-6-luna"), ("chatModelVersion", "2026-09-22"), ("chatModelSku", "DataZoneStandard")):
        assert f"param {parameter} = '{value}'" in private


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
    assert set(subnets) == {"functions", "private-endpoints", "containers"}
    assert subnets["functions"]["delegations"][0]["properties"]["serviceName"] == "Microsoft.App/environments"
    assert "natGateway" in subnets["functions"]
    assert subnets["functions"]["addressPrefix"] != subnets["private-endpoints"]["addressPrefix"]
    assert subnets["containers"]["delegations"][0]["properties"]["serviceName"] == "Microsoft.App/environments"
    assert "natGateway" in subnets["containers"]
    assert len({subnet["addressPrefix"] for subnet in subnets.values()}) == 3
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
