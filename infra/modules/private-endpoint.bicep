@description('Private endpoint name.')
param name string

@description('Workload region.')
param location string

@description('Workload tags.')
param tags object

@description('Dedicated private endpoint subnet, not the Functions integration subnet.')
param subnetId string

@description('New workload resource to expose privately.')
param resourceId string

@description('Provider private-link group IDs.')
param groupIds array

@description('Private DNS zones already linked to the workload VNet.')
param privateDnsZoneIds array

resource endpoint 'Microsoft.Network/privateEndpoints@2024-05-01' = {
  name: name
  location: location
  tags: tags
  properties: {
    subnet: { id: subnetId }
    privateLinkServiceConnections: [
      {
        name: '${name}-connection'
        properties: {
          privateLinkServiceId: resourceId
          groupIds: groupIds
        }
      }
    ]
  }
}

resource dnsGroup 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-05-01' = {
  parent: endpoint
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [for (zoneId, index) in privateDnsZoneIds: {
      name: 'zone-${index}'
      properties: { privateDnsZoneId: zoneId }
    }]
  }
}
