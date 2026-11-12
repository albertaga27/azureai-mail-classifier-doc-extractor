@description('Workload region.')
param location string

@description('Development workload tags; no tenant policy exceptions.')
param tags object

@description('Dedicated Entra API resource client ID, or empty to leave the API locked.')
param apiClientId string

@description('Approved Entra caller application IDs, or empty to leave the API locked.')
param apiAllowedClientIds array

@description('Explicit cloud-test API ingress option; requires configured Entra authentication.')
param enablePublicApiForTesting bool = false

@description('Optional notification action groups; never inferred from another workload.')
param alertActionGroupIds array

@description('Direct chat model.')
param chatModelName string

@description('Pinned model version.')
param chatModelVersion string

@description('Model deployment SKU.')
param chatModelSku string

@description('Model capacity requiring regional/subscription quota.')
param chatModelCapacity int

@description('Account-scoped, paid evidence scanning; synthetic-only default is disabled.')
param enableMalwareScanning bool

@description('Paid malware scan cap in GB per month.')
param scanCapGBPerMonth int

var suffix = uniqueString(resourceGroup().id)
var functionName = 'func-fnol-dev-${suffix}'
var storageNames = ['stfnolrt${suffix}', 'stfnolev${suffix}']
var storageRoles = [
  { account: 0, role: 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b' }
  { account: 0, role: '974c5e8b-45b9-4653-ba55-5f855dd0fb88' }
  { account: 0, role: '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3' }
  { account: 1, role: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe' }
  { account: 1, role: '974c5e8b-45b9-4653-ba55-5f855dd0fb88' }
]
var dnsNames = [
  'privatelink.blob.${environment().suffixes.storage}'
  'privatelink.queue.${environment().suffixes.storage}'
  'privatelink.table.${environment().suffixes.storage}'
  'privatelink.documents.azure.com'
  'privatelink.openai.azure.com'
  'privatelink.cognitiveservices.azure.com'
  'privatelink.azurewebsites.net'
  'privatelink.monitor.azure.com'
  'privatelink.oms.opinsights.azure.com'
  'privatelink.ods.opinsights.azure.com'
  'privatelink.agentsvc.azure-automation.net'
]

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-fnol-dev-${suffix}'
  location: location
  tags: tags
}

resource outboundIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'pip-fnol-egress-${suffix}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    publicIPAllocationMethod: 'Static'
    publicIPAddressVersion: 'IPv4'
  }
}

resource nat 'Microsoft.Network/natGateways@2024-05-01' = {
  name: 'nat-fnol-dev-${suffix}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    idleTimeoutInMinutes: 10
    publicIpAddresses: [{ id: outboundIp.id }]
  }
}

resource subnetSecurity 'Microsoft.Network/networkSecurityGroups@2024-05-01' = [for name in ['integration', 'endpoints']: {
  name: 'nsg-fnol-${name}-${suffix}'
  location: location
  tags: tags
  properties: {
    securityRules: [
      {
        name: 'DenyInternetInbound'
        properties: {
          priority: 100
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourceAddressPrefix: 'Internet'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
    ]
  }
}]

resource network 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-fnol-dev-${suffix}'
  location: location
  tags: tags
  properties: {
    addressSpace: { addressPrefixes: ['10.72.0.0/16'] }
    subnets: [
      {
        name: 'functions'
        properties: {
          addressPrefix: '10.72.1.0/24'
          networkSecurityGroup: { id: subnetSecurity[0].id }
          natGateway: { id: nat.id }
          defaultOutboundAccess: false
          delegations: [
            { name: 'flex', properties: { serviceName: 'Microsoft.App/environments' } }
          ]
        }
      }
      {
        name: 'private-endpoints'
        properties: {
          addressPrefix: '10.72.2.0/24'
          networkSecurityGroup: { id: subnetSecurity[1].id }
          defaultOutboundAccess: false
          privateEndpointNetworkPolicies: 'Enabled'
        }
      }
      {
        name: 'containers'
        properties: {
          addressPrefix: '10.72.4.0/23'
          networkSecurityGroup: { id: subnetSecurity[0].id }
          natGateway: { id: nat.id }
          defaultOutboundAccess: false
          delegations: [
            { name: 'containers', properties: { serviceName: 'Microsoft.App/environments' } }
          ]
        }
      }
    ]
  }
}

resource privateZones 'Microsoft.Network/privateDnsZones@2020-06-01' = [for name in dnsNames: {
  name: name
  location: 'global'
  tags: tags
}]

resource dnsLinks 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = [for (name, index) in dnsNames: {
  parent: privateZones[index]
  name: 'fnol-vnet'
  location: 'global'
  properties: {
    registrationEnabled: false
    virtualNetwork: { id: network.id }
  }
}]

resource accounts 'Microsoft.Storage/storageAccounts@2025-01-01' = [for name in storageNames: {
  // checkov:skip=CKV_AZURE_35:The loop parser misses the literal Deny ACL; compiled-template contract tests enforce it.
  // checkov:skip=CKV_AZURE_206:Approved single-region development uses LRS; production replication is a separate decision.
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

resource containers 'Microsoft.Storage/storageAccounts/blobServices/containers@2025-01-01' = [for (name, index) in storageNames: {
  parent: blobServices[index]
  name: index == 0 ? 'deployment-packages' : 'evidence'
  properties: { publicAccess: 'None' }
}]

resource evidenceQueues 'Microsoft.Storage/storageAccounts/queueServices@2025-01-01' = {
  parent: accounts[1]
  name: 'default'
  properties: {}
}

resource workQueues 'Microsoft.Storage/storageAccounts/queueServices/queues@2025-01-01' = [for name in ['case-work', 'case-work-poison']: {
  parent: evidenceQueues
  name: name
  properties: {}
}]

resource storageAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for grant in storageRoles: {
  scope: accounts[grant.account]
  name: guid(accounts[grant.account].id, identity.id, grant.role)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', grant.role)
  }
}]

resource cosmos 'Microsoft.DocumentDB/databaseAccounts@2025-04-15' = {
  name: 'cos-fnol-dev-${suffix}'
  location: location
  tags: tags
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    locations: [{ locationName: location, failoverPriority: 0, isZoneRedundant: false }]
    capabilities: [{ name: 'EnableServerless' }]
    consistencyPolicy: { defaultConsistencyLevel: 'Session' }
    enableAutomaticFailover: false
    enableMultipleWriteLocations: false
    publicNetworkAccess: 'Disabled'
    isVirtualNetworkFilterEnabled: true
    networkAclBypass: 'None'
    minimalTlsVersion: 'Tls12'
    disableLocalAuth: true
    disableKeyBasedMetadataWriteAccess: true
    backupPolicy: { type: 'Continuous', continuousModeProperties: { tier: 'Continuous7Days' } }
  }
}

resource database 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2025-04-15' = {
  parent: cosmos
  name: 'email-intake'
  properties: { resource: { id: 'email-intake' }, options: {} }
}

var containerDefinitions = [
  { name: 'case-data', partitionKey: '/caseId' }
  { name: 'intake-index', partitionKey: '/key' }
]
resource caseContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2025-04-15' = [for definition in containerDefinitions: {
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
    options: {}
  }
}]

resource caseAccess 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2025-04-15' = {
  parent: cosmos
  name: guid(cosmos.id, identity.id, 'case-data-contributor')
  properties: {
    principalId: identity.properties.principalId
    roleDefinitionId: '${cosmos.id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002'
    scope: cosmos.id
  }
}

var aiDefinitions = [
  { name: 'oai-fnol-dev-${suffix}', kind: 'OpenAI', role: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd' }
  { name: 'di-fnol-dev-${suffix}', kind: 'FormRecognizer', role: 'a97b65f3-24c7-4388-baec-2e87135dc908' }
]
resource aiAccounts 'Microsoft.CognitiveServices/accounts@2025-06-01' = [for definition in aiDefinitions: {
  name: definition.name
  location: location
  tags: tags
  kind: definition.kind
  identity: { type: 'SystemAssigned' }
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: definition.name
    publicNetworkAccess: 'Disabled'
    disableLocalAuth: true
    networkAcls: { defaultAction: 'Deny', ipRules: [], virtualNetworkRules: [] }
  }
}]

resource chatDeployment 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: aiAccounts[0]
  name: chatModelName
  sku: { name: chatModelSku, capacity: chatModelCapacity }
  properties: {
    model: { format: 'OpenAI', name: chatModelName, version: chatModelVersion }
    versionUpgradeOption: 'NoAutoUpgrade'
  }
}

resource aiAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (definition, index) in aiDefinitions: {
  scope: aiAccounts[index]
  name: guid(aiAccounts[index].id, identity.id, definition.role)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', definition.role)
  }
}]

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-fnol-dev-${suffix}'
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    publicNetworkAccessForIngestion: 'Disabled'
    publicNetworkAccessForQuery: 'Disabled'
    features: { enableLogAccessUsingOnlyResourcePermissions: true }
  }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-fnol-dev-${suffix}'
  location: location
  tags: tags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: workspace.id
    DisableLocalAuth: true
    publicNetworkAccessForIngestion: 'Disabled'
    publicNetworkAccessForQuery: 'Disabled'
  }
}

resource telemetryAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: insights
  name: guid(insights.id, identity.id, 'metrics-publisher')
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '3913510d-42f4-4e42-8a64-420c390055eb')
  }
}

resource monitorScope 'Microsoft.Insights/privateLinkScopes@2021-09-01' = {
  name: 'ampls-fnol-dev-${suffix}'
  location: 'global'
  tags: tags
  properties: {
    accessModeSettings: {
      queryAccessMode: 'PrivateOnly'
      ingestionAccessMode: 'PrivateOnly'
    }
  }
}

resource monitorWorkspace 'Microsoft.Insights/privateLinkScopes/scopedResources@2021-09-01' = {
  parent: monitorScope
  name: 'case-logs'
  properties: { linkedResourceId: workspace.id }
}

resource monitorInsights 'Microsoft.Insights/privateLinkScopes/scopedResources@2021-09-01' = {
  parent: monitorScope
  name: 'case-telemetry'
  properties: { linkedResourceId: insights.id }
}

var dataLinks = [
  { name: 'runtime-blob', resourceId: accounts[0].id, group: 'blob', zones: [privateZones[0].id] }
  { name: 'runtime-queue', resourceId: accounts[0].id, group: 'queue', zones: [privateZones[1].id] }
  { name: 'runtime-table', resourceId: accounts[0].id, group: 'table', zones: [privateZones[2].id] }
  { name: 'evidence-blob', resourceId: accounts[1].id, group: 'blob', zones: [privateZones[0].id] }
  { name: 'evidence-queue', resourceId: accounts[1].id, group: 'queue', zones: [privateZones[1].id] }
  { name: 'cosmos', resourceId: cosmos.id, group: 'Sql', zones: [privateZones[3].id] }
  { name: 'openai', resourceId: aiAccounts[0].id, group: 'account', zones: [privateZones[4].id] }
  { name: 'documents', resourceId: aiAccounts[1].id, group: 'account', zones: [privateZones[5].id] }
  {
    name: 'monitor'
    resourceId: monitorScope.id
    group: 'azuremonitor'
    zones: [privateZones[0].id, privateZones[7].id, privateZones[8].id, privateZones[9].id, privateZones[10].id]
  }
]
module dataEndpoints './private-endpoint.bicep' = [for link in dataLinks: {
  name: 'private-${link.name}'
  params: {
    name: 'pe-fnol-${link.name}-${suffix}'
    location: location
    tags: tags
    subnetId: '${network.id}/subnets/private-endpoints'
    resourceId: link.resourceId
    groupIds: [link.group]
    privateDnsZoneIds: link.zones
  }
  dependsOn: [dnsLinks, monitorWorkspace, monitorInsights]
}]

resource hostingPlan 'Microsoft.Web/serverfarms@2024-11-01' = {
  // checkov:skip=CKV_AZURE_225:Development Flex scales to zero; zone-redundant always-ready capacity is not part of this prototype.
  name: 'asp-fnol-dev-${suffix}'
  location: location
  tags: tags
  kind: 'functionapp'
  sku: { name: 'FC1', tier: 'FlexConsumption' }
  properties: { reserved: true, zoneRedundant: false }
}

var authConfigured = !empty(apiClientId) && !empty(apiAllowedClientIds)
resource application 'Microsoft.Web/sites@2024-11-01' = {
  // checkov:skip=CKV_AZURE_212:FC1 uses on-demand scaling, not a fixed two-instance App Service worker pool.
  // checkov:skip=CKV_AZURE_213:Flex host health is platform managed; the case health API deliberately requires Entra authorization.
  // checkov:skip=CKV_AZURE_17:Reviewer authentication uses Entra and private or explicitly enabled test ingress, not client certificates.
  name: functionName
  location: location
  tags: union(tags, { 'azd-service-name': 'backend' })
  kind: 'functionapp,linux'
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    serverFarmId: hostingPlan.id
    httpsOnly: true
    publicNetworkAccess: enablePublicApiForTesting && authConfigured ? 'Enabled' : 'Disabled'
    virtualNetworkSubnetId: '${network.id}/subnets/functions'
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${accounts[0].properties.primaryEndpoints.blob}deployment-packages'
          authentication: {
            type: 'UserAssignedIdentity'
            userAssignedIdentityResourceId: identity.id
          }
        }
      }
      runtime: { name: 'python', version: '3.13' }
      scaleAndConcurrency: { instanceMemoryMB: 2048, maximumInstanceCount: 40 }
    }
    siteConfig: {
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      scmMinTlsVersion: '1.2'
      http20Enabled: true
      appSettings: [
        { name: 'EMAIL_INTAKE_MODE', value: 'azure' }
        { name: 'EMAIL_INTAKE_SYNTHETIC_ONLY', value: 'true' }
        { name: 'MAILBOX_ENABLED', value: 'false' }
        { name: 'MAILBOX_POLL_SCHEDULE', value: '0 */1 * * * *' }
        { name: 'EMAIL_INTAKE_SCAN_REQUIRED', value: string(enableMalwareScanning) }
        { name: 'EMAIL_INTAKE_TASK_HUB', value: 'fnol${suffix}' }
        { name: 'EMAIL_INTAKE_WORK_QUEUE', value: 'case-work' }
        { name: 'EMAIL_INTAKE_STORAGE_ACCOUNT', value: accounts[1].name }
        { name: 'EMAIL_INTAKE_EVIDENCE_CONTAINER', value: 'evidence' }
        { name: 'COSMOS_ENDPOINT', value: cosmos.properties.documentEndpoint }
        { name: 'COSMOS_DATABASE', value: database.name }
        { name: 'AZURE_OPENAI_ENDPOINT', value: 'https://${aiAccounts[0].name}.openai.azure.com/' }
        { name: 'AZURE_OPENAI_DEPLOYMENT_NAME', value: chatDeployment.name }
        { name: 'AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT', value: aiAccounts[1].properties.endpoint }
        { name: 'MICROSOFT_TENANT_ID', value: subscription().tenantId }
        { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
        { name: 'AzureWebJobsStorage__blobServiceUri', value: accounts[0].properties.primaryEndpoints.blob }
        { name: 'AzureWebJobsStorage__queueServiceUri', value: accounts[0].properties.primaryEndpoints.queue }
        { name: 'AzureWebJobsStorage__tableServiceUri', value: accounts[0].properties.primaryEndpoints.table }
        { name: 'AzureWebJobsStorage__credential', value: 'managedidentity' }
        { name: 'AzureWebJobsStorage__clientId', value: identity.properties.clientId }
        { name: 'EvidenceStorage__queueServiceUri', value: accounts[1].properties.primaryEndpoints.queue }
        { name: 'EvidenceStorage__credential', value: 'managedidentity' }
        { name: 'EvidenceStorage__clientId', value: identity.properties.clientId }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: insights.properties.ConnectionString }
        { name: 'APPLICATIONINSIGHTS_AUTHENTICATION_STRING', value: 'ClientId=${identity.properties.clientId};Authorization=AAD' }
      ]
    }
  }
  dependsOn: [dataEndpoints, storageAccess, aiAccess, caseAccess, telemetryAccess, containers, caseContainers]
}

resource authentication 'Microsoft.Web/sites/config@2024-11-01' = {
  // checkov:skip=CKV_AZURE_13:This legacy check only reads authsettings.enabled; V2 platform/globalValidation are contract-tested.
  // checkov:skip=CKV_AZURE_222:The auth child inherits its parent site's disabled public access; this is contract-tested.
  // checkov:skip=CKV_AZURE_65:Flex uses workspace diagnostics, not legacy detailed-error files on the auth config.
  // checkov:skip=CKV_AZURE_66:Function platform logs go to Log Analytics; legacy web-app tracing is not an auth setting.
  // checkov:skip=CKV_AZURE_63:HTTP/function logs use workspace diagnostics, not a legacy auth-config HTTP log property.
  // checkov:skip=CKV_AZURE_88:Flex deploys from managed-identity Blob storage and does not require Azure Files.
  // checkov:skip=CKV_AZURE_80:This is Python 3.13; .NET Framework version is not an auth configuration property.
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

module apiEndpoint './private-endpoint.bicep' = {
  name: 'private-case-api'
  params: {
    name: 'pe-fnol-api-${suffix}'
    location: location
    tags: tags
    subnetId: '${network.id}/subnets/private-endpoints'
    resourceId: application.id
    groupIds: ['sites']
    privateDnsZoneIds: [privateZones[6].id]
  }
}

resource platformLogs 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'fnol-platform-logs'
  scope: application
  properties: {
    workspaceId: workspace.id
    logs: [{ categoryGroup: 'allLogs', enabled: true }]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

resource failureAlert 'Microsoft.Insights/scheduledQueryRules@2023-12-01' = {
  name: 'alert-fnol-failures-${suffix}'
  location: location
  tags: tags
  properties: {
    displayName: 'FNOL technical failures or poison work'
    description: 'Review case state and /operations/poison; never silently discard accepted work.'
    enabled: true
    severity: 2
    evaluationFrequency: 'PT5M'
    windowSize: 'PT5M'
    scopes: [workspace.id]
    criteria: {
      allOf: [
        {
          query: 'AppTraces | where SeverityLevel >= 3 | where Message contains "Poison work" or Message contains "Durable case session failed" | summarize Failures=count()'
          timeAggregation: 'Maximum'
          metricMeasureColumn: 'Failures'
          operator: 'GreaterThan'
          threshold: 0
          failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
        }
      ]
    }
    autoMitigate: true
    actions: { actionGroups: alertActionGroupIds }
  }
}

resource scanning 'Microsoft.Security/defenderForStorageSettings@2022-12-01-preview' = if (enableMalwareScanning) {
  name: 'current'
  scope: accounts[1]
  properties: {
    isEnabled: true
    overrideSubscriptionLevelSettings: true
    malwareScanning: { onUpload: { isEnabled: true, capGBPerMonth: scanCapGBPerMonth } }
    sensitiveDataDiscovery: { isEnabled: false }
  }
}

output functionAppName string = application.name
output privateApiUrl string = 'https://${application.properties.defaultHostName}'
output scmHostName string = first(filter(application.properties.hostNameSslStates, state => state.hostType == 'Repository'))!.name!
output workloadIdentity object = {
  resourceId: identity.id
  clientId: identity.properties.clientId
  principalId: identity.properties.principalId
}
output resources object = {
  networkId: network.id
  runtimeStorage: accounts[0].id
  evidenceStorage: accounts[1].id
  cosmos: cosmos.id
  openai: aiAccounts[0].id
  documentIntelligence: aiAccounts[1].id
  workspace: workspace.id
  applicationInsights: insights.id
}
output serviceEndpoints object = {
  cosmos: cosmos.properties.documentEndpoint
  openai: 'https://${aiAccounts[0].name}.openai.azure.com/'
  chatDeployment: chatDeployment.name
  documentIntelligence: aiAccounts[1].properties.endpoint
}
