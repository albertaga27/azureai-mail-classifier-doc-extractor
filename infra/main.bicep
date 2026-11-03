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

@description('Optional existing Azure Monitor action group IDs for failure notifications.')
param alertActionGroupIds array = []

@description('Direct Azure OpenAI chat model, not a hosted agent.')
param chatModelName string = 'gpt-4.1-mini'

@description('Explicit model version; verify availability/retirement before deployment.')
param chatModelVersion string = '2025-04-14'

@description('Model deployment SKU.')
param chatModelSku string = 'GlobalStandard'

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
