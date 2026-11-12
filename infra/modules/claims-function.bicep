@description('Workload region.')
param location string

@description('Environment resource tags.')
param tags object

@allowed(['intake', 'simulator'])
@description('Independently deployed claims Function role.')
param role string

@description('User-assigned identity dedicated to this Function App.')
param workloadIdentity object

@description('Dedicated claims data resources and host storage names.')
param claimsResources object

@description('Shared private network and monitoring resource IDs.')
param sharedResources object

@description('Direct Cosmos, model and OCR endpoints.')
param serviceEndpoints object

@description('Single-tenant claims API application client ID.')
param apiClientId string

@description('Approved portal and simulator caller application IDs.')
param apiAllowedClientIds array

@description('Private intake API URL, required only for the simulator.')
param intakeUrl string = ''

var suffix = uniqueString(resourceGroup().id)
var hostStorageName = claimsResources.hostStorageNames[role == 'intake' ? 0 : 1]
var authConfigured = !empty(apiClientId) && !empty(apiAllowedClientIds)

resource storage 'Microsoft.Storage/storageAccounts@2025-01-01' existing = {
  name: hostStorageName
}
resource insights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: last(split(sharedResources.applicationInsights, '/'))
}

resource plan 'Microsoft.Web/serverfarms@2024-11-01' = {
  name: 'asp-claims-${role}-${suffix}'
  location: location
  tags: tags
  kind: 'functionapp'
  sku: { name: 'FC1', tier: 'FlexConsumption' }
  properties: { reserved: true, zoneRedundant: false }
}

resource application 'Microsoft.Web/sites@2024-11-01' = {
  name: 'func-claims-${role}-${suffix}'
  location: location
  tags: union(tags, { 'azd-service-name': 'claims${role}' })
  kind: 'functionapp,linux'
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${workloadIdentity.resourceId}': {} }
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    publicNetworkAccess: 'Disabled'
    virtualNetworkSubnetId: '${sharedResources.networkId}/subnets/functions'
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${storage.properties.primaryEndpoints.blob}deployment-packages'
          authentication: {
            type: 'UserAssignedIdentity'
            userAssignedIdentityResourceId: workloadIdentity.resourceId
          }
        }
      }
      runtime: { name: 'python', version: '3.13' }
      scaleAndConcurrency: { instanceMemoryMB: 2048, maximumInstanceCount: 10 }
    }
    siteConfig: {
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      scmMinTlsVersion: '1.2'
      http20Enabled: true
      appSettings: [
        { name: 'CLAIMS_MODE', value: 'azure' }
        { name: 'CLAIMS_MODEL_MODE', value: 'azure' }
        { name: 'CLAIMS_FUNCTION_ROLE', value: role }
        { name: 'CLAIMS_WORKER_ENABLED', value: 'false' }
        { name: 'CLAIMS_SIMULATOR_ENABLED', value: string(role == 'simulator') }
        { name: 'CLAIMS_SYNTHETIC_ONLY', value: 'true' }
        { name: 'CLAIMS_TENANT_ID', value: subscription().tenantId }
        { name: 'CLAIMS_API_AUDIENCE', value: apiClientId }
        { name: 'CLAIMS_CLIENT_ID', value: workloadIdentity.clientId }
        { name: 'AZURE_CLIENT_ID', value: workloadIdentity.clientId }
        { name: 'AZURE_TENANT_ID', value: subscription().tenantId }
        { name: 'CLAIMS_STORAGE_ACCOUNT', value: claimsResources.dataStorageName }
        { name: 'CLAIMS_EVIDENCE_CONTAINER', value: 'claim-evidence' }
        { name: 'CLAIMS_ARTIFACT_CONTAINER', value: 'claim-artifacts' }
        { name: 'CLAIMS_COSMOS_ENDPOINT', value: serviceEndpoints.cosmos }
        { name: 'CLAIMS_COSMOS_DATABASE', value: claimsResources.cosmosDatabase }
        { name: 'CLAIMS_CHECKPOINT_CONTAINER', value: 'graph-checkpoints' }
        { name: 'CLAIMS_SERVICEBUS_NAMESPACE', value: claimsResources.serviceBusNamespace }
        { name: 'CLAIMS_QUEUE_NAME', value: claimsResources.queueName }
        { name: 'CLAIMS_OPENAI_ENDPOINT', value: serviceEndpoints.openai }
        { name: 'CLAIMS_OPENAI_DEPLOYMENT', value: serviceEndpoints.chatDeployment }
        { name: 'CLAIMS_OPENAI_API_VERSION', value: 'v1' }
        { name: 'CLAIMS_DOCUMENT_ENDPOINT', value: serviceEndpoints.documentIntelligence }
        { name: 'CLAIMS_INTAKE_URL', value: intakeUrl }
        { name: 'CLAIMS_INTAKE_AUDIENCE', value: 'api://${apiClientId}' }
        { name: 'AzureWebJobsStorage__blobServiceUri', value: storage.properties.primaryEndpoints.blob }
        { name: 'AzureWebJobsStorage__queueServiceUri', value: storage.properties.primaryEndpoints.queue }
        { name: 'AzureWebJobsStorage__tableServiceUri', value: storage.properties.primaryEndpoints.table }
        { name: 'AzureWebJobsStorage__credential', value: 'managedidentity' }
        { name: 'AzureWebJobsStorage__clientId', value: workloadIdentity.clientId }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: insights.properties.ConnectionString }
        { name: 'APPLICATIONINSIGHTS_AUTHENTICATION_STRING', value: 'ClientId=${workloadIdentity.clientId};Authorization=AAD' }
      ]
    }
  }
}

resource authentication 'Microsoft.Web/sites/config@2024-11-01' = {
  parent: application
  name: 'authsettingsV2'
  properties: {
    platform: { enabled: true }
    globalValidation: { requireAuthentication: true, unauthenticatedClientAction: 'Return401' }
    httpSettings: { requireHttps: true }
    identityProviders: authConfigured ? {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: apiClientId
          openIdIssuer: '${environment().authentication.loginEndpoint}${subscription().tenantId}/v2.0'
        }
        validation: {
          allowedAudiences: [apiClientId, 'api://${apiClientId}']
          defaultAuthorizationPolicy: { allowedApplications: apiAllowedClientIds }
        }
      }
    } : {}
  }
}

resource ftpPolicy 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2024-11-01' = {
  parent: application
  name: 'ftp'
  properties: { allow: false }
}

resource scmPolicy 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2024-11-01' = {
  parent: application
  name: 'scm'
  properties: { allow: false }
}

module privateApi './private-endpoint.bicep' = {
  name: 'claims-${role}-private-api'
  params: {
    name: 'pe-claims-${role}-api-${suffix}'
    location: location
    tags: tags
    subnetId: '${sharedResources.networkId}/subnets/private-endpoints'
    resourceId: application.id
    groupIds: ['sites']
    privateDnsZoneIds: [resourceId('Microsoft.Network/privateDnsZones', 'privatelink.azurewebsites.net')]
  }
}

output functionAppName string = application.name
output apiUrl string = 'https://${application.properties.defaultHostName}'
output scmHostName string = first(filter(application.properties.hostNameSslStates, state => state.hostType == 'Repository'))!.name!
