// Azure Container Apps deployment for AI SRS Generator with Memory.
// PREPARED ONLY: nothing here has been deployed or validated against a live subscription.
//   az deployment group create -g <rg> -f infrastructure/main.bicep -p infrastructure/main.parameters.example.json
targetScope = 'resourceGroup'

@description('Short name prefix, lowercase letters/digits')
param prefix string = 'srsgen'
param location string = resourceGroup().location
@description('Container image for the API and worker (same image, different command)')
param apiImage string
param webImage string
@secure()
param postgresAdminPassword string
@secure()
param jwtSecret string
@description('OIDC issuer and client id for production sign-in')
param oidcIssuer string
param oidcClientId string
@secure()
param oidcClientSecret string
param frontendOrigin string
param tenantId string = subscription().tenantId

var uniq = uniqueString(resourceGroup().id)

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${prefix}-logs-${uniq}'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${prefix}-ai-${uniq}'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
  }
}

// PostgreSQL Flexible Server with the pgvector extension allow-listed (CREATE EXTENSION runs in migration 0001).
resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2023-12-01-preview' = {
  name: '${prefix}-pg-${uniq}'
  location: location
  sku: {
    name: 'Standard_B2s'
    tier: 'Burstable'
  }
  properties: {
    version: '16'
    administratorLogin: 'srsadmin'
    administratorLoginPassword: postgresAdminPassword
    storage: { storageSizeGB: 32 }
    backup: { backupRetentionDays: 7 }
  }
}

resource pgDb 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2023-12-01-preview' = {
  parent: pg
  name: 'srs'
}

resource pgExt 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2023-12-01-preview' = {
  parent: pg
  name: 'azure.extensions'
  properties: {
    value: 'VECTOR'
    source: 'user-override'
  }
  dependsOn: [pgDb]
}

resource pgFirewall 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2023-12-01-preview' = {
  parent: pg
  name: 'AllowAzureServices'
  properties: {
    startIpAddress: '0.0.0.0'
    endIpAddress: '0.0.0.0'
  }
}

// Azure Cache for Redis (Celery broker). TLS only (rediss://, port 6380).
resource redis 'Microsoft.Cache/redis@2024-03-01' = {
  name: '${prefix}-redis-${uniq}'
  location: location
  properties: {
    sku: {
      name: 'Basic'
      family: 'C'
      capacity: 0
    }
    enableNonSslPort: false
    minimumTlsVersion: '1.2'
  }
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: '${prefix}${uniq}'
  location: location
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource blobSvc 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource blobContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobSvc
  name: 'srs-files'
  properties: { publicAccess: 'None' }
}

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: '${prefix}-kv-${uniq}'
  location: location
  properties: {
    sku: {
      family: 'A'
      name: 'standard'
    }
    tenantId: tenantId
    enableRbacAuthorization: true
    enableSoftDelete: true
  }
}

var dbUrl = 'postgresql+psycopg://srsadmin:${postgresAdminPassword}@${pg.properties.fullyQualifiedDomainName}:5432/srs?sslmode=require'

resource secDb 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'database-url'
  properties: { value: dbUrl }
}

resource secJwt 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'jwt-secret'
  properties: { value: jwtSecret }
}

resource secOidc 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'oidc-client-secret'
  properties: { value: oidcClientSecret }
}

resource secRedis 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'redis-url'
  properties: { value: 'rediss://:${redis.listKeys().primaryKey}@${redis.properties.hostName}:6380/0' }
}

resource secBlob 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'storage-connection'
  properties: {
    value: 'DefaultEndpointsProtocol=https;AccountName=${storage.name};AccountKey=${storage.listKeys().keys[0].value};EndpointSuffix=${environment().suffixes.storage}'
  }
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${prefix}-id-${uniq}'
  location: location
}

// Key Vault Secrets User for the app identity
resource kvRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, identity.id, 'secrets-user')
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
  }
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${prefix}-env-${uniq}'
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

var kvBase = kv.properties.vaultUri
var secretRefs = [
  { name: 'database-url', keyVaultUrl: '${kvBase}secrets/database-url', identity: identity.id }
  { name: 'jwt-secret', keyVaultUrl: '${kvBase}secrets/jwt-secret', identity: identity.id }
  { name: 'oidc-client-secret', keyVaultUrl: '${kvBase}secrets/oidc-client-secret', identity: identity.id }
  { name: 'redis-url', keyVaultUrl: '${kvBase}secrets/redis-url', identity: identity.id }
  { name: 'storage-connection', keyVaultUrl: '${kvBase}secrets/storage-connection', identity: identity.id }
]

var appEnv = [
  { name: 'APP_ENV', value: 'production' }
  { name: 'AUTH_MODE', value: 'oidc' }
  { name: 'JOB_EXECUTION', value: 'celery' }
  { name: 'STORAGE_BACKEND', value: 'azure' }
  { name: 'CORS_ORIGINS', value: frontendOrigin }
  { name: 'FRONTEND_URL', value: frontendOrigin }
  { name: 'OIDC_ISSUER', value: oidcIssuer }
  { name: 'OIDC_CLIENT_ID', value: oidcClientId }
  { name: 'DATABASE_URL', secretRef: 'database-url' }
  { name: 'JWT_SECRET', secretRef: 'jwt-secret' }
  { name: 'OIDC_CLIENT_SECRET', secretRef: 'oidc-client-secret' }
  { name: 'REDIS_URL', secretRef: 'redis-url' }
  { name: 'AZURE_STORAGE_CONNECTION_STRING', secretRef: 'storage-connection' }
  { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsights.properties.ConnectionString }
]

resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-api'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      secrets: secretRefs
      ingress: {
        external: true
        targetPort: 8000
        allowInsecure: false
      }
    }
    template: {
      containers: [
        {
          name: 'api'
          image: apiImage
          env: appEnv
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          probes: [
            { type: 'Liveness', httpGet: { path: '/health', port: 8000 } }
            { type: 'Readiness', httpGet: { path: '/ready', port: 8000 } }
          ]
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 3
        rules: [
          { name: 'http', http: { metadata: { concurrentRequests: '40' } } }
        ]
      }
    }
  }
  dependsOn: [kvRole, secDb, secJwt, secOidc, secRedis, secBlob]
}

resource worker 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-worker'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    managedEnvironmentId: env.id
    configuration: { secrets: secretRefs }
    template: {
      containers: [
        {
          name: 'worker'
          image: apiImage
          command: ['celery']
          args: ['-A', 'app.tasks.worker.celery_app', 'worker', '--loglevel=INFO', '--concurrency=2']
          env: appEnv
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 3
      }
    }
  }
  dependsOn: [kvRole, secDb, secJwt, secOidc, secRedis, secBlob]
}

resource web 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-web'
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: {
        external: true
        targetPort: 80
        allowInsecure: false
      }
    }
    template: {
      containers: [
        {
          name: 'web'
          image: webImage
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 2
      }
    }
  }
}

output apiUrl string = 'https://${api.properties.configuration.ingress.fqdn}'
output webUrl string = 'https://${web.properties.configuration.ingress.fqdn}'
output keyVaultName string = kv.name
