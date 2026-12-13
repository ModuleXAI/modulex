targetScope = 'subscription'

@minLength(1)
@maxLength(32)
param environmentName string
param location string
@secure()
param administratorPassword string
@secure()
param databaseSettings object
@secure()
param registry object = {}
param image string = 'ghcr.io/modulexai/modulex:0.1.0-rc.1'

var tags = { 'azd-env-name': environmentName }
resource group 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-modulex-${environmentName}'
  location: location
  tags: tags
}

module stack 'stack.bicep' = {
  name: 'modulex-${uniqueString(deployment().name)}'
  scope: group
  params: {
    location: location
    tags: tags
    image: image
    administratorPassword: administratorPassword
    databaseSettings: databaseSettings
    registry: registry
  }
}

output AZURE_RESOURCE_GROUP string = group.name
output MODULEX_URL string = stack.outputs.workspaceUrl
output MODULEX_APP_NAME string = stack.outputs.appName
