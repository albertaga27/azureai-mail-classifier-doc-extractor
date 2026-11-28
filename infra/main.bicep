targetScope = 'subscription'

@description('Environment tag used by Azure Developer CLI.')
param environmentName string = 'dev'

@description('New dedicated development resource group; no existing reference-repository resources are reused.')
param resourceGroupName string = 'rg-fnol-intake-dev'

@description('Development region. Verify service/model availability and subscription quota before deployment.')
param location string = 'swedencentral'

@description('Dedicated Entra API application client ID. Empty keeps the API locked.')
param apiClientId string = ''

@description('Entra client applications allowed to obtain API access; empty keeps the API locked.')
param apiAllowedClientIds array = []

@description('Opt-in authenticated public API ingress for cloud testing. Data services stay private; unconfigured API authentication keeps ingress private.')
param enablePublicApiForTesting bool = false

@description('Provision the independent claims services and static reviewer portal alongside FNOL.')
param enableFullSolution bool = false

@description('Dedicated single-tenant claims API application client ID.')
param claimsApiClientId string = ''

@description('Static Web Apps management region; content is delivered globally.')
param staticWebLocation string = 'westeurope'

@description('Approved confidential portal web application client ID.')
param portalClientId string = ''

@description('Published claims engine image; azd supplies this after publishing.')
param claimsEngineImage string = ''

@description('Published backend-only portal image; azd supplies this after publishing.')
param portalApiImage string = ''

@description('Enable hosted portal sign-in only after private secret initialization.')
param portalSecretsReady bool = false

@description('Only checked-in synthetic evidence is supplied to the private seed job.')
param syntheticSeedPayload string = ''

@description('Bounded, source-only packages supplied to the private Function publisher job.')
param functionPackageChunks array = []

@description('Optional existing Azure Monitor action group IDs for failure notifications.')
param alertActionGroupIds array = []

@description('Direct Azure OpenAI chat model, not a hosted agent.')
param chatModelName string = 'gpt-6-luna'

@description('Explicit model version; verify availability/retirement before deployment.')
param chatModelVersion string = '2026-09-22'

@description('Model deployment SKU. DataZoneStandard in the default EU region confines inference to the Microsoft-defined EU data zone; GlobalStandard permits global processing.')
param chatModelSku string = 'DataZoneStandard'

@description('Model deployment capacity in the selected SKU; requires subscription quota.')
@minValue(1)
param chatModelCapacity int = 10

@description('Enable paid malware scanning only on the new evidence account. Required before real mailbox intake.')
param enableMalwareScanning bool = false

@description('Paid upload scan cap; files without a clean verdict remain blocked.')
@minValue(1)
param scanCapGBPerMonth int = 100

var tags = {
  workload: 'fnol-intake'
  environment: environmentName
  'azd-env-name': environmentName
  dataClassification: 'synthetic-only'
  managedBy: 'bicep'
}

resource workloadGroup 'Microsoft.Resources/resourceGroups@2025-04-01' = {
  name: resourceGroupName
  location: location
  tags: tags
}

module foundation './modules/foundation.bicep' = {
  name: 'fnol-development-foundation'
  scope: workloadGroup
  params: {
    location: location
    tags: tags
    apiClientId: apiClientId
    apiAllowedClientIds: apiAllowedClientIds
    enablePublicApiForTesting: enablePublicApiForTesting
    alertActionGroupIds: alertActionGroupIds
    chatModelName: chatModelName
    chatModelVersion: chatModelVersion
    chatModelSku: chatModelSku
    chatModelCapacity: chatModelCapacity
    enableMalwareScanning: enableMalwareScanning
    scanCapGBPerMonth: scanCapGBPerMonth
  }
}

module claimsData './modules/claims-data.bicep' = if (enableFullSolution) {
  name: 'claims-data'
  scope: workloadGroup
  params: {
    location: location
    tags: tags
    sharedResources: foundation.outputs.resources
  }
}

module claimsIntake './modules/claims-function.bicep' = if (enableFullSolution) {
  name: 'claims-intake'
  scope: workloadGroup
  params: {
    location: location
    tags: tags
    role: 'intake'
    workloadIdentity: claimsData!.outputs.workloadIdentities[0]
    claimsResources: claimsData!.outputs.resources
    sharedResources: foundation.outputs.resources
    serviceEndpoints: foundation.outputs.serviceEndpoints
    apiClientId: claimsApiClientId
    apiAllowedClientIds: concat(apiAllowedClientIds, [claimsData!.outputs.workloadIdentities[1].clientId])
  }
}

module claimsSimulator './modules/claims-function.bicep' = if (enableFullSolution) {
  name: 'claims-simulator'
  scope: workloadGroup
  params: {
    location: location
    tags: tags
    role: 'simulator'
    workloadIdentity: claimsData!.outputs.workloadIdentities[1]
    claimsResources: claimsData!.outputs.resources
    sharedResources: foundation.outputs.resources
    serviceEndpoints: foundation.outputs.serviceEndpoints
    apiClientId: claimsApiClientId
    apiAllowedClientIds: apiAllowedClientIds
    intakeUrl: claimsIntake!.outputs.apiUrl
  }
}

module portalHosting './modules/portal-hosting.bicep' = if (enableFullSolution) {
  name: 'portal-hosting'
  scope: workloadGroup
  params: {
    location: location
    staticWebLocation: staticWebLocation
    tags: tags
    sharedResources: foundation.outputs.resources
    engineIdentity: claimsData!.outputs.workloadIdentities[2]
  }
}

module claimsContainers './modules/claims-containers.bicep' = if (enableFullSolution) {
  name: 'claims-containers'
  scope: workloadGroup
  params: {
    location: location
    tags: tags
    hostingResources: portalHosting!.outputs.resources
    portalIdentity: portalHosting!.outputs.portalWorkloadIdentity
    engineIdentity: claimsData!.outputs.workloadIdentities[2]
    claimsResources: claimsData!.outputs.resources
    serviceEndpoints: foundation.outputs.serviceEndpoints
    fnolApiUrl: foundation.outputs.privateApiUrl
    simulatorApiUrl: claimsSimulator!.outputs.apiUrl
    fnolApiClientId: apiClientId
    claimsApiClientId: claimsApiClientId
    portalClientId: portalClientId
    engineImage: claimsEngineImage
    portalImage: portalApiImage
    portalSecretsReady: portalSecretsReady
    syntheticSeedPayload: syntheticSeedPayload
  }
}

module privatePublisher './modules/private-publisher.bicep' = if (enableFullSolution) {
  name: 'private-function-publisher'
  scope: workloadGroup
  params: {
    location: location
    tags: tags
    hostingResources: portalHosting!.outputs.resources
    image: claimsEngineImage
    packageChunks: functionPackageChunks
    functionTargets: [
      { service: 'backend', name: foundation.outputs.functionAppName, scmHostName: foundation.outputs.scmHostName }
      { service: 'claimsintake', name: claimsIntake!.outputs.functionAppName, scmHostName: claimsIntake!.outputs.scmHostName }
      { service: 'claimssimulator', name: claimsSimulator!.outputs.functionAppName, scmHostName: claimsSimulator!.outputs.scmHostName }
    ]
  }
}

output resourceGroupId string = workloadGroup.id
output functionAppName string = foundation.outputs.functionAppName
output privateApiUrl string = foundation.outputs.privateApiUrl
output workloadIdentity object = foundation.outputs.workloadIdentity
output resources object = foundation.outputs.resources
output serviceEndpoints object = foundation.outputs.serviceEndpoints
output apiAuthenticationConfigured bool = !empty(apiClientId) && !empty(apiAllowedClientIds)
output publicApiEnabled bool = enablePublicApiForTesting && !empty(apiClientId) && !empty(apiAllowedClientIds)
output AZURE_RESOURCE_GROUP string = workloadGroup.name
output AZURE_FUNCTION_APP_NAME string = foundation.outputs.functionAppName
output AZURE_TENANT_ID string = subscription().tenantId
output EMAIL_INTAKE_API_URL string = foundation.outputs.privateApiUrl
output claimsResources object = enableFullSolution ? claimsData!.outputs.resources : {}
output AZURE_CLAIMS_INTAKE_FUNCTION_NAME string = enableFullSolution ? claimsIntake!.outputs.functionAppName : ''
output AZURE_CLAIMS_SIMULATOR_FUNCTION_NAME string = enableFullSolution ? claimsSimulator!.outputs.functionAppName : ''
output CLAIMS_INTAKE_API_URL string = enableFullSolution ? claimsIntake!.outputs.apiUrl : ''
output CLAIMS_SIMULATOR_API_URL string = enableFullSolution ? claimsSimulator!.outputs.apiUrl : ''
output CLAIMS_SIMULATOR_PRINCIPAL_ID string = enableFullSolution ? claimsData!.outputs.workloadIdentities[1].principalId : ''
output AZURE_CONTAINER_REGISTRY_NAME string = enableFullSolution ? portalHosting!.outputs.resources.registryName : ''
output AZURE_CONTAINER_REGISTRY_ENDPOINT string = enableFullSolution ? portalHosting!.outputs.resources.registryEndpoint : ''
output AZURE_STATIC_WEB_APP_NAME string = enableFullSolution ? portalHosting!.outputs.resources.staticSiteName : ''
output PORTAL_URL string = enableFullSolution ? 'https://${portalHosting!.outputs.resources.staticSiteHostName}' : ''
output PORTAL_KEY_VAULT_NAME string = enableFullSolution ? portalHosting!.outputs.resources.vaultName : ''
output PORTAL_KEY_VAULT_ID string = enableFullSolution ? portalHosting!.outputs.resources.vaultId : ''
output PORTAL_REDIS_ID string = enableFullSolution ? portalHosting!.outputs.resources.redisId : ''
output PORTAL_REDIS_HOST_NAME string = enableFullSolution ? portalHosting!.outputs.resources.redisHostName : ''
output AZURE_CLAIMS_ENGINE_NAME string = enableFullSolution ? claimsContainers!.outputs.claimsEngineName : ''
output AZURE_PORTAL_API_NAME string = enableFullSolution ? claimsContainers!.outputs.portalApiName : ''
output PORTAL_API_RESOURCE_ID string = enableFullSolution ? claimsContainers!.outputs.portalApiId : ''
output CLAIMS_ENGINE_API_URL string = enableFullSolution ? claimsContainers!.outputs.claimsEngineApiUrl : ''
output CLAIMS_SEED_JOB_RESOURCE_ID string = enableFullSolution ? claimsContainers!.outputs.seedJobResourceId : ''
output FUNCTION_PUBLISH_JOB_RESOURCE_ID string = enableFullSolution ? privatePublisher!.outputs.jobResourceId : ''
