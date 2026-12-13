param location string
param tags object
param image string
@secure()
param administratorPassword string
@secure()
param databaseSettings object
@secure()
param registry object

var token = uniqueString(resourceGroup().id)
var name = 'modulex-${token}'
var user = 'mxowner'
var database = 'modulex'
var serviceSubnetId = resourceId('Microsoft.Network/virtualNetworks/subnets', network.name, 'apps')
var dbSubnetId = resourceId('Microsoft.Network/virtualNetworks/subnets', network.name, 'postgres')

resource egress 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'modulex-egress'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: { publicIPAllocationMethod: 'Static' }
}

resource nat 'Microsoft.Network/natGateways@2024-05-01' = {
  name: 'modulex-nat'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    publicIpAddresses: [{ id: egress.id }]
  }
}

resource network 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'modulex-vnet'
  location: location
  tags: tags
  properties: {
    addressSpace: { addressPrefixes: ['10.72.0.0/16'] }
    subnets: [
      {
        name: 'apps'
        properties: {
          addressPrefix: '10.72.0.0/23'
          natGateway: { id: nat.id }
          delegations: [
            {
              name: 'containers'
              properties: { serviceName: 'Microsoft.App/environments' }
            }
          ]
        }
      }
      {
        name: 'postgres'
        properties: {
          addressPrefix: '10.72.2.0/24'
          delegations: [
            {
              name: 'postgres'
              properties: { serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers' }
            }
          ]
        }
      }
    ]
  }
}

resource zone 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: 'private-${token}.postgres.database.azure.com'
  location: 'global'
  tags: tags
}
resource link 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  name: 'modulex-link'
  parent: zone
  location: 'global'
  tags: tags
  properties: {
    registrationEnabled: false
    virtualNetwork: { id: network.id }
  }
}

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: 'mxpg-${token}'
  location: location
  tags: tags
  sku: {
    name: 'Standard_B2s'
    tier: 'Burstable'
  }
  properties: {
    createMode: 'Default'
    version: '15'
    administratorLogin: user
    administratorLoginPassword: administratorPassword
    storage: {
      storageSizeGB: 32
      autoGrow: 'Enabled'
    }
    backup: { backupRetentionDays: 14 }
    authConfig: {
      activeDirectoryAuth: 'Disabled'
      passwordAuth: 'Enabled'
    }
    network: {
      publicNetworkAccess: 'Disabled'
      delegatedSubnetResourceId: dbSubnetId
      privateDnsZoneArmResourceId: zone.id
    }
  }
  dependsOn: [link]
}

resource extensions 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: pg
  name: 'azure.extensions'
  properties: {
    value: 'VECTOR,PG_TRGM'
    source: 'user-override'
  }
}

resource appDb 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: pg
  name: database
  properties: {
    charset: 'UTF8'
  }
  dependsOn: [extensions]
}

resource environment 'Microsoft.App/managedEnvironments@2025-01-01' = {
  name: 'env-${name}'
  location: location
  tags: tags
  properties: {
    vnetConfiguration: {
      internal: false
      infrastructureSubnetId: serviceSubnetId
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
  }
}

var origin = 'https://${name}.${environment.properties.defaultDomain}'
var settingsDir = '/mnt/modulex'
var databaseEnv = {
  name: 'MODULEX_DATABASE_CONFIG'
  value: '${settingsDir}/settings.json'
}
var settingsMount = {
  volumeName: 'settings'
  mountPath: settingsDir
}
var containers = {
  cpu: json('2.0')
  memory: '4Gi'
}
var registrySecrets = empty(registry) ? [] : [
  {
    name: 'registry-password'
    value: registry.token
  }
]

resource app 'Microsoft.App/containerApps@2025-01-01' = {
  name: name
  location: location
  tags: tags
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Multiple'
      ingress: {
        external: true
        allowInsecure: false
        targetPort: 8080
        transport: 'auto'
        traffic: [
          {
            latestRevision: true
            weight: 100
          }
        ]
      }
      registries: empty(registry) ? [] : [
        {
          server: 'ghcr.io'
          username: registry.user
          passwordSecretRef: 'registry-password'
        }
      ]
      secrets: concat([
        {
          name: 'database-settings'
          value: string(union(databaseSettings, {
            host: pg.properties.fullyQualifiedDomainName
            port: 5432
            database: database
            user: 'modulex_app'
          }))
        }
        {
          name: 'database-admin'
          value: string({ user: user, password: administratorPassword })
        }
      ], registrySecrets)
    }
    template: {
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
      terminationGracePeriodSeconds: 60
      volumes: [
        {
          name: 'settings'
          storageType: 'Secret'
          secrets: [
            {
              secretRef: 'database-settings'
              path: 'settings.json'
            }
          ]
        }
        {
          name: 'admin'
          storageType: 'Secret'
          secrets: [
            {
              secretRef: 'database-admin'
              path: 'admin.json'
            }
          ]
        }
      ]
      // The one-time process has the admin mount. The running application never receives it.
      initContainers: [
        {
          name: 'database-init'
          image: image
          command: ['/opt/modulex/py/.venv/bin/python', '-B', '/opt/modulex/deploy/postgres_bootstrap.py']
          resources: containers
          env: [
            databaseEnv
            {
              name: 'MODULEX_DATABASE_ADMIN'
              value: '/mnt/admin/admin.json'
            }
          ]
          volumeMounts: [
            settingsMount
            {
              volumeName: 'admin'
              mountPath: '/mnt/admin'
            }
          ]
        }
      ]
      containers: [
        {
          name: 'modulex'
          image: image
          resources: containers
          env: [
            databaseEnv
            {
              name: 'PUBLIC_URL'
              value: origin
            }
            {
              name: 'MODULEX_HOSTING'
              value: 'azure'
            }
          ]
          volumeMounts: [settingsMount]
          probes: [
            {
              type: 'Startup'
              tcpSocket: { port: 8080 }
              periodSeconds: 5
              failureThreshold: 60
            }
            {
              type: 'Readiness'
              tcpSocket: { port: 8080 }
              periodSeconds: 5
              failureThreshold: 3
            }
            {
              type: 'Liveness'
              tcpSocket: { port: 8080 }
              periodSeconds: 20
              failureThreshold: 5
            }
          ]
        }
      ]
    }
  }
  dependsOn: [appDb]
}

output workspaceUrl string = origin
output appName string = app.name
