@description('Region for the independent claims workload.')
param location string

@description('Tags shared by resources in this environment.')
param tags object

@description('Private network, Cosmos, model, OCR and monitoring resources from the FNOL foundation.')
param sharedResources object

var suffix = uniqueString(resourceGroup().id)
var identityRoles = ['intake', 'simulator', 'engine']
var storageNames = ['stclint${suffix}', 'stclsim${suffix}', 'stcldata${suffix}']
var hostStorageRoles = [
  { account: 0, identity: 0, role: 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b' }
  { account: 0, identity: 0, role: '974c5e8b-45b9-4653-ba55-5f855dd0fb88' }
  { account: 0, identity: 0, role: '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3' }
  { account: 1, identity: 1, role: 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b' }
  { account: 1, identity: 1, role: '974c5e8b-45b9-4653-ba55-5f855dd0fb88' }
  { account: 1, identity: 1, role: '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3' }
]

resource identities 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = [for role in identityRoles: {
  name: 'id-claims-${role}-${suffix}'
  location: location
  tags: tags
}]

resource accounts 'Microsoft.Storage/storageAccounts@2025-01-01' = [for name in storageNames: {
  name: name
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    allowCrossTenantReplication: false
    defaultToOAuthAuthentication: true
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    publicNetworkAccess: 'Disabled'
    networkAcls: { defaultAction: 'Deny', bypass: 'None' }
    encryption: {
      keySource: 'Microsoft.Storage'
      requireInfrastructureEncryption: true
      services: {
        blob: { enabled: true, keyType: 'Account' }
        file: { enabled: true, keyType: 'Account' }
        queue: { enabled: true, keyType: 'Account' }
        table: { enabled: true, keyType: 'Account' }
      }
    }
  }
}]

resource blobServices 'Microsoft.Storage/storageAccounts/blobServices@2025-01-01' = [for (name, index) in storageNames: {
  parent: accounts[index]
  name: 'default'
  properties: {
    isVersioningEnabled: true
    deleteRetentionPolicy: { enabled: true, days: 7 }
    containerDeleteRetentionPolicy: { enabled: true, days: 7 }
  }
}]

resource hostPackages 'Microsoft.Storage/storageAccounts/blobServices/containers@2025-01-01' = [for index in range(0, 2): {
  parent: blobServices[index]
  name: 'deployment-packages'
  properties: { publicAccess: 'None' }
}]

resource dataContainers 'Microsoft.Storage/storageAccounts/blobServices/containers@2025-01-01' = [for name in ['claim-evidence', 'claim-artifacts']: {
  parent: blobServices[2]
  name: name
  properties: { publicAccess: 'None' }
}]

resource hostAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for grant in hostStorageRoles: {
  scope: accounts[grant.account]
  name: guid(accounts[grant.account].id, identities[grant.identity].id, grant.role)
  properties: {
    principalId: identities[grant.identity].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', grant.role)
  }
}]

resource evidenceAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (role, index) in identityRoles: {
  scope: accounts[2]
  name: guid(accounts[2].id, identities[index].id, 'claims-blob-access')
  properties: {
    principalId: identities[index].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', index == 2 ? 'ba92f5b4-2d11-453d-a403-e96b0029c9fe' : '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1')
  }
}]

resource scanResultReader 'Microsoft.Authorization/roleDefinitions@2022-04-01' = {
  name: guid(resourceGroup().id, 'claims-evidence-scan-reader')
  properties: {
    roleName: 'Claims Evidence Scan Reader (${suffix})'
    description: 'Read Defender malware scan verdicts for this environment claims evidence.'
    type: 'CustomRole'
    permissions: [{
      actions: []
      notActions: []
      dataActions: ['Microsoft.Storage/storageAccounts/blobServices/containers/blobs/tags/read']
      notDataActions: []
    }]
    assignableScopes: [resourceGroup().id]
  }
}

resource scanResultAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: dataContainers[0]
  name: guid(dataContainers[0].id, identities[2].id, 'claims-scan-read')
  properties: {
    principalId: identities[2].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: scanResultReader.id
  }
}

resource cosmos 'Microsoft.DocumentDB/databaseAccounts@2025-04-15' existing = {
  name: last(split(sharedResources.cosmos, '/'))
}

resource database 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2025-04-15' = {
  parent: cosmos
  name: 'claims-assessment'
  properties: { resource: { id: 'claims-assessment' } }
}

var containerDefinitions = [
  { name: 'claim-runs', partitionKey: '/caseId' }
  { name: 'graph-checkpoints', partitionKey: '/partition_key' }
]
resource stateContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2025-04-15' = [for definition in containerDefinitions: {
  parent: database
  name: definition.name
  properties: {
    resource: {
      id: definition.name
      partitionKey: { paths: [definition.partitionKey], kind: 'Hash', version: 2 }
      indexingPolicy: {
        indexingMode: 'consistent'
        automatic: true
        includedPaths: [{ path: '/*' }]
        excludedPaths: [{ path: '/"_etag"/?' }]
      }
    }
  }
}]

resource stateAccess 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2025-04-15' = [for (role, index) in identityRoles: {
  parent: cosmos
  name: guid(cosmos.id, identities[index].id, database.name)
  properties: {
    principalId: identities[index].properties.principalId
    roleDefinitionId: '${cosmos.id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002'
    scope: '${cosmos.id}/dbs/${database.name}'
  }
}]

resource serviceBus 'Microsoft.ServiceBus/namespaces@2026-01-01' = {
  name: 'sb-claims-${suffix}'
  location: location
  tags: tags
  sku: { name: 'Premium', tier: 'Premium', capacity: 1 }
  properties: {
    disableLocalAuth: true
    minimumTlsVersion: '1.2'
    publicNetworkAccess: 'Disabled'
    premiumMessagingPartitions: 1
  }
}

resource queue 'Microsoft.ServiceBus/namespaces/queues@2026-01-01' = {
  parent: serviceBus
  name: 'claim-updates'
  properties: {
    requiresSession: true
    requiresDuplicateDetection: true
    duplicateDetectionHistoryTimeWindow: 'P1D'
    deadLetteringOnMessageExpiration: true
    defaultMessageTimeToLive: 'P14D'
    lockDuration: 'PT1M'
    maxDeliveryCount: 10
    maxSizeInMegabytes: 1024
    maxMessageSizeInKilobytes: 1024
    enablePartitioning: false
    enableBatchedOperations: true
  }
}

var busGrants = [
  { identity: 0, role: '69a216fc-b8fb-44d8-bc22-1f3c2cd27a39' }
  { identity: 2, role: '4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0' }
]
resource busAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for grant in busGrants: {
  scope: queue
  name: guid(queue.id, identities[grant.identity].id, grant.role)
  properties: {
    principalId: identities[grant.identity].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', grant.role)
  }
}]

resource serviceBusZone 'Microsoft.Network/privateDnsZones@2020-06-01' = {
  name: 'privatelink.servicebus.windows.net'
  location: 'global'
  tags: tags
}

resource serviceBusDnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = {
  parent: serviceBusZone
  name: 'claims-vnet'
  location: 'global'
  properties: {
    registrationEnabled: false
    virtualNetwork: { id: sharedResources.networkId }
  }
}

var endpointDefinitions = [
  { name: 'intake-blob', resourceId: accounts[0].id, group: 'blob', zone: resourceId('Microsoft.Network/privateDnsZones', 'privatelink.blob.${environment().suffixes.storage}') }
  { name: 'intake-queue', resourceId: accounts[0].id, group: 'queue', zone: resourceId('Microsoft.Network/privateDnsZones', 'privatelink.queue.${environment().suffixes.storage}') }
  { name: 'intake-table', resourceId: accounts[0].id, group: 'table', zone: resourceId('Microsoft.Network/privateDnsZones', 'privatelink.table.${environment().suffixes.storage}') }
  { name: 'simulator-blob', resourceId: accounts[1].id, group: 'blob', zone: resourceId('Microsoft.Network/privateDnsZones', 'privatelink.blob.${environment().suffixes.storage}') }
  { name: 'simulator-queue', resourceId: accounts[1].id, group: 'queue', zone: resourceId('Microsoft.Network/privateDnsZones', 'privatelink.queue.${environment().suffixes.storage}') }
  { name: 'simulator-table', resourceId: accounts[1].id, group: 'table', zone: resourceId('Microsoft.Network/privateDnsZones', 'privatelink.table.${environment().suffixes.storage}') }
  { name: 'data-blob', resourceId: accounts[2].id, group: 'blob', zone: resourceId('Microsoft.Network/privateDnsZones', 'privatelink.blob.${environment().suffixes.storage}') }
  { name: 'servicebus', resourceId: serviceBus.id, group: 'namespace', zone: serviceBusZone.id }
]
module endpoints './private-endpoint.bicep' = [for definition in endpointDefinitions: {
  name: 'claims-private-${definition.name}'
  params: {
    name: 'pe-claims-${definition.name}-${suffix}'
    location: location
    tags: tags
    subnetId: '${sharedResources.networkId}/subnets/private-endpoints'
    resourceId: definition.resourceId
    groupIds: [definition.group]
    privateDnsZoneIds: [definition.zone]
  }
}]

resource openai 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: last(split(sharedResources.openai, '/'))
}
resource documents 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: last(split(sharedResources.documentIntelligence, '/'))
}
resource insights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: last(split(sharedResources.applicationInsights, '/'))
}

resource modelAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: openai
  name: guid(openai.id, identities[2].id, 'claims-model')
  properties: {
    principalId: identities[2].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd')
  }
}
resource documentAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: documents
  name: guid(documents.id, identities[2].id, 'claims-documents')
  properties: {
    principalId: identities[2].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'a97b65f3-24c7-4388-baec-2e87135dc908')
  }
}
resource telemetryAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (role, index) in identityRoles: {
  scope: insights
  name: guid(insights.id, identities[index].id, 'claims-telemetry')
  properties: {
    principalId: identities[index].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '3913510d-42f4-4e42-8a64-420c390055eb')
  }
}]

resource evidenceScanning 'Microsoft.Security/defenderForStorageSettings@2022-12-01-preview' = {
  name: 'current'
  scope: accounts[2]
  properties: {
    isEnabled: true
    overrideSubscriptionLevelSettings: true
    malwareScanning: { onUpload: { isEnabled: true, capGBPerMonth: 10 } }
    sensitiveDataDiscovery: { isEnabled: false }
  }
}

output workloadIdentities array = [for (role, index) in identityRoles: {
  role: role
  resourceId: identities[index].id
  clientId: identities[index].properties.clientId
  principalId: identities[index].properties.principalId
}]
output resources object = {
  hostStorageNames: take(storageNames, 2)
  dataStorageName: accounts[2].name
  cosmosDatabase: database.name
  serviceBusNamespace: '${serviceBus.name}.servicebus.windows.net'
  queueName: queue.name
}
