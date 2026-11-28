@description('Workload region.')
param location string

@description('Environment resource tags.')
param tags object

@description('Private container environment and authenticated registry.')
param hostingResources object

@description('Only the three dedicated Function Apps and their platform-generated SCM hosts.')
param functionTargets array

@description('Published, hardened claims image containing the private publisher entry point.')
param image string = ''

@description('Bounded base64 source-package chunks; no credentials or private settings.')
param packageChunks array = []

var suffix = uniqueString(resourceGroup().id)
var activeChunks = filter(packageChunks, chunk => !empty(chunk))
var chunkEnvironment = [for (chunk, index) in activeChunks: {
  name: 'FUNCTION_PACKAGE_CHUNK_${index}'
  value: chunk
}]

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-function-publisher-${suffix}'
  location: location
  tags: tags
}

resource applications 'Microsoft.Web/sites@2024-11-01' existing = [for target in functionTargets: {
  name: target.name
}]

resource publishAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (target, index) in functionTargets: {
  scope: applications[index]
  name: guid(applications[index].id, identity.id, 'private-publish')
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'de139f84-1756-47ae-9be6-808fbbe84772')
  }
}]

resource registry 'Microsoft.ContainerRegistry/registries@2025-11-01' existing = {
  name: hostingResources.registryName
}

resource pullAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: registry
  name: guid(registry.id, identity.id, 'private-publish-image')
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
  }
}

resource publisher 'Microsoft.App/jobs@2026-07-01' = {
  name: 'job-func-pub-${suffix}'
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    environmentId: hostingResources.environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 3600
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      registries: [{ server: hostingResources.registryEndpoint, identity: identity.id }]
    }
    template: {
      containers: [{
        name: 'publisher'
        image: empty(image) ? 'gcr.io/distroless/nodejs24-debian13:nonroot@sha256:088a01637f22908632ba09018be2e0b516f2fa6f7869c191d29491139db43c78' : image
        command: ['python', '-m', 'claim_assessment.publish_functions']
        env: concat([
          { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
          { name: 'FUNCTION_PUBLISH_TARGETS', value: string(functionTargets) }
          { name: 'FUNCTION_PACKAGE_CHUNK_COUNT', value: string(length(activeChunks)) }
        ], chunkEnvironment)
        resources: { cpu: json('0.5'), memory: '1Gi' }
      }]
    }
  }
}

output jobResourceId string = publisher.id
