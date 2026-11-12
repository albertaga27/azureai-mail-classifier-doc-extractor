@description('Workload region.')
param location string

@description('Environment resource tags.')
param tags object

@description('Container environment, registry, vault and static-site resources.')
param hostingResources object

@description('Portal backend managed identity.')
param portalIdentity object

@description('Independent claims engine managed identity.')
param engineIdentity object

@description('Independent claims storage, state and queue configuration.')
param claimsResources object

@description('Direct model, OCR and Cosmos endpoints.')
param serviceEndpoints object

@description('Private FNOL API URL.')
param fnolApiUrl string

@description('Private synthetic simulator API URL.')
param simulatorApiUrl string

@description('FNOL API application client ID.')
param fnolApiClientId string

@description('Claims API application client ID.')
param claimsApiClientId string

@description('Approved confidential portal web application client ID.')
param portalClientId string

@description('Published claims engine image; empty bootstraps the deployment target only.')
param engineImage string = ''

@description('Published backend-only portal image; empty bootstraps the deployment target only.')
param portalImage string = ''

@description('Enable approved OIDC after the private vault has been populated.')
param portalSecretsReady bool = false

@description('Base64 JSON containing only hash-verified checked-in synthetic evidence.')
param syntheticSeedPayload string = ''

var suffix = uniqueString(resourceGroup().id)
var engineName = 'ca-claims-engine-${suffix}'
var portalName = 'ca-portal-api-${suffix}'
var engineConfigured = !empty(engineImage)
var portalConfigured = !empty(portalImage)
var bootstrapImage = 'gcr.io/distroless/nodejs24-debian13:nonroot@sha256:088a01637f22908632ba09018be2e0b516f2fa6f7869c191d29491139db43c78'
var bootstrapCommand = [
  '/nodejs/bin/node'
  '--input-type=module'
  '-e'
  'import {createServer} from "node:http"; createServer((request,response)=>{response.writeHead(503,{"Content-Type":"application/json"});response.end(JSON.stringify({status:"initializing"}));}).listen(8080,"0.0.0.0");'
]
var portalOrigin = 'https://${hostingResources.staticSiteHostName}'
var portalSecretNames = ['portal-oidc-secret', 'portal-session-secret', 'portal-redis-url']
var portalSecrets = [for name in portalSecretNames: {
  name: name
  keyVaultUrl: '${hostingResources.vaultUri}secrets/${name}'
  identity: portalIdentity.resourceId
}]

var engineSettings = [
  { name: 'CLAIMS_MODE', value: 'azure' }
  { name: 'CLAIMS_MODEL_MODE', value: 'azure' }
  { name: 'CLAIMS_WORKER_ENABLED', value: 'true' }
  { name: 'CLAIMS_SIMULATOR_ENABLED', value: 'false' }
  { name: 'CLAIMS_SYNTHETIC_ONLY', value: 'true' }
  { name: 'CLAIMS_TENANT_ID', value: subscription().tenantId }
  { name: 'CLAIMS_API_AUDIENCE', value: claimsApiClientId }
  { name: 'CLAIMS_CLIENT_ID', value: engineIdentity.clientId }
  { name: 'AZURE_CLIENT_ID', value: engineIdentity.clientId }
  { name: 'AZURE_TENANT_ID', value: subscription().tenantId }
  { name: 'AZURE_TOKEN_CREDENTIALS', value: 'ManagedIdentityCredential' }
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
]

resource engine 'Microsoft.App/containerApps@2026-07-01' = {
  name: engineName
  location: location
  tags: union(tags, { 'azd-service-name': 'claimsengine' })
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${engineIdentity.resourceId}': {} }
  }
  properties: {
    environmentId: hostingResources.environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 8080, transport: 'http', allowInsecure: false }
      registries: [{ server: hostingResources.registryEndpoint, identity: engineIdentity.resourceId }]
    }
    template: {
      containers: [{
        name: 'claimsengine'
        image: engineConfigured ? engineImage : bootstrapImage
        command: engineConfigured ? [] : bootstrapCommand
        env: engineSettings
        resources: { cpu: 1, memory: '2Gi' }
        probes: [{
          type: 'Startup'
          tcpSocket: { port: 8080 }
          initialDelaySeconds: 10
          periodSeconds: 5
          failureThreshold: 60
        }]
      }]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

resource seedJob 'Microsoft.App/jobs@2026-07-01' = {
  name: 'job-claims-seed-${suffix}'
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${engineIdentity.resourceId}': {} }
  }
  properties: {
    environmentId: hostingResources.environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 600
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      registries: [{ server: hostingResources.registryEndpoint, identity: engineIdentity.resourceId }]
    }
    template: {
      containers: [{
        name: 'seed'
        image: engineConfigured ? engineImage : bootstrapImage
        command: ['python', '-m', 'claim_assessment.seed']
        env: concat(engineSettings, [{ name: 'CLAIMS_SEED_PAYLOAD', value: syntheticSeedPayload }])
        resources: { cpu: json('0.25'), memory: '0.5Gi' }
      }]
    }
  }
}

var portalSettings = [
  { name: 'NODE_ENV', value: 'production' }
  { name: 'HOST', value: '0.0.0.0' }
  { name: 'PORT', value: '8080' }
  { name: 'PORTAL_SERVE_STATIC', value: 'false' }
  { name: 'PORTAL_AUTH_BASE_PATH', value: '/api/auth' }
  { name: 'PORTAL_BACKEND_HOST', value: '${portalName}.${hostingResources.environmentDomain}' }
  { name: 'PORTAL_ORIGIN', value: portalOrigin }
  { name: 'PORTAL_AUTH_MODE', value: portalSecretsReady ? 'oidc' : 'locked' }
  { name: 'PORTAL_AUTH_APPROVED', value: portalSecretsReady ? 'true' : 'false' }
  { name: 'PORTAL_OIDC_ISSUER', value: '${environment().authentication.loginEndpoint}${subscription().tenantId}/v2.0' }
  { name: 'PORTAL_OIDC_CLIENT_ID', value: portalClientId }
  { name: 'PORTAL_FNOL_API_URL', value: fnolApiUrl }
  { name: 'PORTAL_FNOL_SCOPE', value: 'api://${fnolApiClientId}/access_as_user' }
  { name: 'PORTAL_CLAIMS_API_URL', value: 'https://${engine.properties.configuration.ingress.fqdn}' }
  { name: 'PORTAL_CLAIMS_SCOPE', value: 'api://${claimsApiClientId}/access_as_user' }
  { name: 'PORTAL_SIMULATOR_API_URL', value: simulatorApiUrl }
  { name: 'PORTAL_SIMULATOR_SCOPE', value: 'api://${claimsApiClientId}/access_as_user' }
]

resource portalApi 'Microsoft.App/containerApps@2026-07-01' = {
  name: portalName
  location: location
  tags: union(tags, { 'azd-service-name': 'portalapi' })
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${portalIdentity.resourceId}': {} }
  }
  properties: {
    environmentId: hostingResources.environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: true, targetPort: 8080, transport: 'http', allowInsecure: false }
      registries: [{ server: hostingResources.registryEndpoint, identity: portalIdentity.resourceId }]
      secrets: portalSecretsReady ? portalSecrets : []
    }
    template: {
      containers: [{
        name: 'portalapi'
        image: portalConfigured ? portalImage : bootstrapImage
        command: portalConfigured ? [] : bootstrapCommand
        env: concat(portalSettings, portalSecretsReady ? [
          { name: 'PORTAL_OIDC_CLIENT_SECRET', secretRef: 'portal-oidc-secret' }
          { name: 'PORTAL_SESSION_SECRET', secretRef: 'portal-session-secret' }
          { name: 'PORTAL_REDIS_URL', secretRef: 'portal-redis-url' }
        ] : [])
        resources: { cpu: json('0.25'), memory: '0.5Gi' }
        probes: [{
          type: 'Startup'
          tcpSocket: { port: 8080 }
          initialDelaySeconds: 5
          periodSeconds: 5
          failureThreshold: 60
        }]
      }]
      scale: { minReplicas: 0, maxReplicas: 2 }
    }
  }
}

resource linkedAuthentication 'Microsoft.App/containerApps/authConfigs@2026-07-01' = {
  parent: portalApi
  name: 'current'
  properties: {
    platform: { enabled: true }
    globalValidation: { unauthenticatedClientAction: 'Return401', excludedPaths: ['/healthz'] }
    httpSettings: { requireHttps: true }
    identityProviders: {
      azureStaticWebApps: {
        enabled: true
        registration: { clientId: hostingResources.staticSiteHostName }
      }
    }
  }
}

resource staticSite 'Microsoft.Web/staticSites@2025-03-01' existing = {
  name: hostingResources.staticSiteName
}
resource linkedBackend 'Microsoft.Web/staticSites/linkedBackends@2025-03-01' = {
  parent: staticSite
  name: portalApi.name
  properties: { backendResourceId: portalApi.id, region: location }
  dependsOn: [linkedAuthentication]
}

output claimsEngineName string = engine.name
output claimsEngineApiUrl string = 'https://${engine.properties.configuration.ingress.fqdn}'
output portalApiName string = portalApi.name
output portalApiId string = portalApi.id
output portalApiUrl string = 'https://${portalApi.properties.configuration.ingress.fqdn}'
output seedJobResourceId string = seedJob.id
