@description('Region for container hosting and private portal data.')
param location string

@description('Supported EU management region for the globally delivered static site.')
param staticWebLocation string

@description('Environment resource tags.')
param tags object

@description('Shared VNet and Log Analytics resource IDs.')
param sharedResources object

@description('Managed identity used by the independent claims engine.')
param engineIdentity object

var suffix = uniqueString(resourceGroup().id)

resource portalIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-portal-${suffix}'
  location: location
  tags: tags
}

resource registry 'Microsoft.ContainerRegistry/registries@2025-11-01' = {
  name: 'acrclaims${suffix}'
  location: location
  tags: tags
  sku: { name: 'Basic' }
  properties: {
    adminUserEnabled: false
    anonymousPullEnabled: false
    publicNetworkAccess: 'Enabled'
    networkRuleBypassOptions: 'None'
  }
}

var pullPrincipals = [portalIdentity.properties.principalId, engineIdentity.principalId]
resource registryAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for index in range(0, 2): {
  scope: registry
  name: guid(registry.id, index == 0 ? portalIdentity.id : engineIdentity.resourceId, 'AcrPull')
  properties: {
    principalId: pullPrincipals[index]
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
  }
}]

resource containerEnvironment 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: 'cae-claims-${suffix}'
  location: location
  tags: tags
  properties: {
    publicNetworkAccess: 'Enabled'
    vnetConfiguration: {
      infrastructureSubnetId: '${sharedResources.networkId}/subnets/containers'
      internal: false
    }
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    appLogsConfiguration: { destination: 'azure-monitor' }
    peerTrafficConfiguration: { encryption: { enabled: true } }
    zoneRedundant: false
  }
}

resource environmentLogs 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'claims-container-logs'
  scope: containerEnvironment
  properties: {
    workspaceId: sharedResources.workspace
    logs: [
      { category: 'ContainerAppConsoleLogs', enabled: true }
      { category: 'ContainerAppSystemLogs', enabled: true }
    ]
  }
}

resource sessions 'Microsoft.Cache/redisEnterprise@2025-07-01' = {
  name: 'redis-claims-${suffix}'
  location: location
  tags: tags
  sku: { name: 'Balanced_B0' }
  properties: {
    highAvailability: 'Disabled'
    minimumTlsVersion: '1.2'
    publicNetworkAccess: 'Disabled'
  }
}

resource sessionDatabase 'Microsoft.Cache/redisEnterprise/databases@2025-07-01' = {
  parent: sessions
  name: 'default'
  properties: {
    accessKeysAuthentication: 'Enabled'
    clientProtocol: 'Encrypted'
    clusteringPolicy: 'NoCluster'
    evictionPolicy: 'NoEviction'
    port: 10000
    persistence: { aofEnabled: false, rdbEnabled: false }
  }
}

resource vault 'Microsoft.KeyVault/vaults@2026-05-15' = {
  name: 'kv-claims-${suffix}'
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    enablePurgeProtection: true
    softDeleteRetentionInDays: 7
    enabledForDeployment: false
    enabledForDiskEncryption: false
    enabledForTemplateDeployment: false
    publicNetworkAccess: 'Disabled'
    networkAcls: { defaultAction: 'Deny', bypass: 'None' }
  }
}

resource secretAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: vault
  name: guid(vault.id, portalIdentity.id, 'portal-secrets')
  properties: {
    principalId: portalIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
  }
}

var privateZoneNames = ['privatelink.redis.azure.net', 'privatelink.vaultcore.azure.net']
resource privateZones 'Microsoft.Network/privateDnsZones@2020-06-01' = [for name in privateZoneNames: {
  name: name
  location: 'global'
  tags: tags
}]

resource dnsLinks 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = [for (name, index) in privateZoneNames: {
  parent: privateZones[index]
  name: 'portal-vnet'
  location: 'global'
  properties: {
    registrationEnabled: false
    virtualNetwork: { id: sharedResources.networkId }
  }
}]

var endpointDefinitions = [
  { name: 'sessions', resourceId: sessions.id, group: 'redisEnterprise', zone: privateZones[0].id }
  { name: 'vault', resourceId: vault.id, group: 'vault', zone: privateZones[1].id }
]
module privateEndpoints './private-endpoint.bicep' = [for definition in endpointDefinitions: {
  name: 'portal-private-${definition.name}'
  params: {
    name: 'pe-portal-${definition.name}-${suffix}'
    location: location
    tags: tags
    subnetId: '${sharedResources.networkId}/subnets/private-endpoints'
    resourceId: definition.resourceId
    groupIds: [definition.group]
    privateDnsZoneIds: [definition.zone]
  }
}]

resource portal 'Microsoft.Web/staticSites@2025-03-01' = {
  name: 'swa-claims-${suffix}'
  location: staticWebLocation
  tags: union(tags, { 'azd-service-name': 'portal' })
  sku: { name: 'Standard', tier: 'Standard' }
  properties: {
    provider: 'Custom'
    allowConfigFileUpdates: true
    publicNetworkAccess: 'Enabled'
    stagingEnvironmentPolicy: 'Disabled'
    buildProperties: { skipGithubActionWorkflowGeneration: true }
  }
}

output portalWorkloadIdentity object = {
  resourceId: portalIdentity.id
  clientId: portalIdentity.properties.clientId
  principalId: portalIdentity.properties.principalId
}
output resources object = {
  environmentId: containerEnvironment.id
  environmentName: containerEnvironment.name
  environmentDomain: containerEnvironment.properties.defaultDomain
  registryName: registry.name
  registryEndpoint: registry.properties.loginServer
  vaultName: vault.name
  vaultId: vault.id
  vaultUri: vault.properties.vaultUri
  redisId: sessions.id
  redisHostName: sessions.properties.hostName
  staticSiteName: portal.name
  staticSiteId: portal.id
  staticSiteHostName: portal.properties.defaultHostname
}
