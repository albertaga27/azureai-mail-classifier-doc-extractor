using './main.bicep'

// Direct private deployment; a main.bicepparam would shadow azd's environment mapping.
param resourceGroupName = 'rg-fnol-intake-dev'
param location = 'swedencentral'

// Populate with the dedicated API registration and approved calling clients before deployment.
param apiClientId = ''
param apiAllowedClientIds = []
param enablePublicApiForTesting = false
param alertActionGroupIds = []

// Confirm this version, SKU and quota in the target subscription before deployment.
param chatModelName = 'gpt-6-luna'
param chatModelVersion = '2026-09-22'
param chatModelSku = 'DataZoneStandard'
param chatModelCapacity = 10

param enableMalwareScanning = false
