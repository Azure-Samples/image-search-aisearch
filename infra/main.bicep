targetScope = 'subscription'

@minLength(1)
@maxLength(64)
@description('Name of the environment that can be used as part of naming resource convention')
param environmentName string

@minLength(1)
@description('Primary location for all resources')
param location string

@description('Id of the user or app to assign application roles')
param principalId string = ''

@description('Name of the resource group the search service and deployed embedding model are in')
param resourceGroupName string  = ''// Set in main.parameters.json

@allowed([ 'free', 'basic', 'standard', 'standard2', 'standard3', 'storage_optimized_l1', 'storage_optimized_l2' ])
param searchServiceSkuName string // Set in main.parameters.json

@description('Display name of Computer Vision API account')
param computerVisionAccountName string = '' // Set in main.parameters.json

@description('SKU for Computer Vision API')
param computerVisionSkuName string // Set in main.parameters.json

param computerVisionLocation string = '' // Set in main.parameters.json

param computerVisionResourceGroupName string = '' // Set in main.parameters.json

param searchServiceLocation string = '' // set in main.parameters.json

param searchServiceName string = '' // Set in main.parameters.json

param searchServiceResourceGroupName string = ''// Set in main.parameters.json

param semanticSearchSkuName string = '' // Set in main.parameters.json

param storageLocation string = '' // Set in main.parameters.json

param storageResourceGroupName string = '' // Set in main.parameters.json

param storageAccountName string = '' // Set in main.parameters.json

param apiServiceLocation string = '' // Set in main.parameters.json

param apiServiceResourceGroupName string = '' // Set in main.parameters.json

param logAnalyticsName string = '' // Set in main.parameters.json

param applicationInsightsName string = '' // Set in main.parameters.json

param searchIndexName string = '' // Set in main.parameters.json
@description('Optional private blob container for a custom image dataset')
param imageContainerName string = '' // Set in main.parameters.json

@description('Deploy both Container Apps and their hosting resources. Set to false to run the web app and MCP server locally.')
param deployApps bool = true // Set in main.parameters.json

param acaExists bool = false // Set in main.parameters.json

param mcpExists bool = false // Set in main.parameters.json

// Azure OpenAI parameters
param openAiServiceName string = '' // Set in main.parameters.json
param openAiLocation string = '' // Set in main.parameters.json
param openAiSkuName string = 'S0' // Set in main.parameters.json
param openAiResourceGroupName string = '' // Set in main.parameters.json
param chatCompletionModelName string = 'gpt-4.1-mini' // Set in main.parameters.json
param chatCompletionDeploymentName string = 'gpt-4.1-mini' // Set in main.parameters.json
param chatCompletionModelVersion string = '2025-04-14' // Set in main.parameters.json
param chatCompletionDeploymentCapacity int = 100 // Set in main.parameters.json
param chatCompletionDeploymentSkuName string = 'GlobalStandard' // Set in main.parameters.json

// MAI image model parameters
@description('Deploy an AI Services account with an MAI image model deployment for MCP image generation.')
param deployMaiImage bool = false // Set in main.parameters.json
param maiServiceName string = '' // Set in main.parameters.json
@description('Location of the MAI account. Pick a region where the MAI image model is available, such as westcentralus.')
param maiLocation string = 'westcentralus' // Set in main.parameters.json
param maiResourceGroupName string = '' // Set in main.parameters.json
param maiSkuName string = 'S0' // Set in main.parameters.json
param maiImageModelName string = 'MAI-Image-2.7' // Set in main.parameters.json
param maiImageDeploymentName string = 'MAI-Image-2.7' // Set in main.parameters.json
param maiImageModelVersion string = '2026-11-02' // Set in main.parameters.json
param maiImageDeploymentSkuName string = 'GlobalStandard' // Set in main.parameters.json
param maiImageDeploymentCapacity int = 1 // Set in main.parameters.json

@description('Whether the deployment is running on GitHub Actions')
param runningOnGh string = ''

var principalType = empty(runningOnGh) ? 'User' : 'ServicePrincipal'

// Cannot use semantic search on free tier
var actualSemanticSearchSkuName = searchServiceSkuName == 'free' ? 'disabled' : semanticSearchSkuName

// Tags that should be applied to all resources.
// 
// Note that 'azd-service-name' tags should be applied separately to service host resources.
// Example usage:
//   tags: union(tags, { 'azd-service-name': <service name in azure.yaml> })
var tags = {
  'azd-env-name': environmentName
}

var abbrs = loadJsonContent('./abbreviations.json')
var resourceToken = toLower(uniqueString(subscription().id, environmentName, location))

resource resourceGroup 'Microsoft.Resources/resourceGroups@2022-09-01' = {
  name: empty(resourceGroupName) ? '${abbrs.resourcesResourceGroups}${environmentName}' : resourceGroupName
  location: location
  tags: tags
}

resource searchServiceResourceGroup 'Microsoft.Resources/resourceGroups@2022-09-01' existing = if (!empty(searchServiceResourceGroupName)) {
  name: !empty(searchServiceResourceGroupName) ? searchServiceResourceGroupName : resourceGroup.name
}

resource apiServiceResourceGroup 'Microsoft.Resources/resourceGroups@2022-09-01' existing = if (!empty(apiServiceResourceGroupName)) {
  name: !empty(apiServiceResourceGroupName) ? apiServiceResourceGroupName : resourceGroup.name
}

resource storageResourceGroup 'Microsoft.Resources/resourceGroups@2022-09-01' existing = if (!empty(storageResourceGroupName)) {
  name: !empty(storageResourceGroupName) ? storageResourceGroupName : resourceGroup.name
}

resource computerVisionResourceGroup 'Microsoft.Resources/resourceGroups@2022-09-01' existing = if (!empty(computerVisionResourceGroupName)) {
  name: !empty(computerVisionResourceGroupName) ? computerVisionResourceGroupName : resourceGroup.name
}

resource openAiResourceGroup 'Microsoft.Resources/resourceGroups@2022-09-01' existing = if (!empty(openAiResourceGroupName)) {
  name: !empty(openAiResourceGroupName) ? openAiResourceGroupName : resourceGroup.name
}

resource maiResourceGroup 'Microsoft.Resources/resourceGroups@2022-09-01' existing = if (!empty(maiResourceGroupName)) {
  name: !empty(maiResourceGroupName) ? maiResourceGroupName : resourceGroup.name
}

var maiAccountName = !empty(maiServiceName) ? maiServiceName : '${abbrs.cognitiveServicesAccounts}mai${resourceToken}'

module searchService 'core/search/search-services.bicep' = {
  name: 'search-service'
  scope: searchServiceResourceGroup
  params: {
    name: empty(searchServiceName) ? '${abbrs.searchSearchServices}${resourceToken}' : searchServiceName
    location: empty(searchServiceLocation) ? location : searchServiceLocation
    authOptions: {
      aadOrApiKey: {
        aadAuthFailureMode: 'http401WithBearerChallenge'  
      }
    }
    sku: {
      name: searchServiceSkuName
    }
    semanticSearch: actualSemanticSearchSkuName
    tags: tags
  }
}

// Backing storage for sample data
module storage './core/storage/storage-account.bicep' = {
  name: 'storage'
  scope: storageResourceGroup
  params: {
    name: !empty(storageAccountName) ? storageAccountName : '${abbrs.storageStorageAccounts}${resourceToken}'
    location: empty(storageLocation) ? location : storageLocation
    tags: tags
    allowBlobPublicAccess: false
  }
}

// Storage contributor role to upload sample data
module storageContribRoleUser 'core/security/role.bicep' = {
  scope: storageResourceGroup
  name: 'storage-contribrole-user'
  params: {
    principalId: principalId
    roleDefinitionId: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
    principalType: principalType
  }
}

// Monitor application with Azure Monitor
module monitoring './core/monitor/monitoring.bicep' = if (deployApps) {
  name: 'monitoring'
  scope: apiServiceResourceGroup
  params: {
    location: empty(apiServiceLocation) ? location : apiServiceLocation
    tags: tags
    logAnalyticsName: !empty(logAnalyticsName) ? logAnalyticsName : '${abbrs.operationalInsightsWorkspaces}${resourceToken}'
    applicationInsightsName: !empty(applicationInsightsName) ? applicationInsightsName : '${abbrs.insightsComponents}${resourceToken}'
  }
}

// Computer vision account for vision embeddings
module computerVision 'core/ai/cognitiveservices.bicep' = {
  name: 'computervision'
  scope: computerVisionResourceGroup
  params: {
    name: !empty(computerVisionAccountName) ? computerVisionAccountName : '${abbrs.cognitiveServicesAccounts}viz${resourceToken}'
    location: empty(computerVisionLocation) ? location : computerVisionLocation
    kind: 'CognitiveServices'
    sku: {
      name: computerVisionSkuName
    }
  }
}

// Azure OpenAI for chat completion (image verbalization)
module openAi 'br/public:avm/res/cognitive-services/account:0.7.2' = {
  name: 'openai'
  scope: openAiResourceGroup
  params: {
    name: !empty(openAiServiceName) ? openAiServiceName : '${abbrs.cognitiveServicesAccounts}openai${resourceToken}'
    location: empty(openAiLocation) ? location : openAiLocation
    tags: tags
    kind: 'OpenAI'
    customSubDomainName: !empty(openAiServiceName)
      ? openAiServiceName
      : '${abbrs.cognitiveServicesAccounts}openai${resourceToken}'
    publicNetworkAccess: 'Enabled'
    networkAcls: {
      defaultAction: 'Allow'
    }
    sku: openAiSkuName
    deployments: [
      {
        name: chatCompletionDeploymentName
        model: {
          format: 'OpenAI'
          name: chatCompletionModelName
          version: chatCompletionModelVersion
        }
        sku: {
          name: chatCompletionDeploymentSkuName
          capacity: chatCompletionDeploymentCapacity
        }
      }
    ]
  }
}

// AI Services (Foundry) account for MAI image generation and editing
module mai 'br/public:avm/res/cognitive-services/account:0.14.0' = if (deployMaiImage) {
  name: 'mai'
  scope: maiResourceGroup
  params: {
    name: maiAccountName
    location: maiLocation
    tags: tags
    kind: 'AIServices'
    customSubDomainName: maiAccountName
    publicNetworkAccess: 'Enabled'
    networkAcls: {
      defaultAction: 'Allow'
    }
    disableLocalAuth: true
    sku: maiSkuName
    deployments: [
      {
        name: maiImageDeploymentName
        model: {
          format: 'Microsoft'
          name: maiImageModelName
          version: maiImageModelVersion
        }
        sku: {
          name: maiImageDeploymentSkuName
          capacity: maiImageDeploymentCapacity
        }
      }
    ]
    // Local user and hosted MCP identity permissions.
    roleAssignments: concat(empty(principalId) ? [] : [
      {
        principalId: principalId
        principalType: principalType
        roleDefinitionIdOrName: 'a97b65f3-24c7-4388-baec-2e87135dc908' // Cognitive Services User
      }
    ], deployApps ? [
      {
        principalId: mcp!.outputs.identityPrincipalId
        principalType: 'ServicePrincipal'
        roleDefinitionIdOrName: 'a97b65f3-24c7-4388-baec-2e87135dc908' // Cognitive Services User
      }
    ] : [])
  }
}

// Container apps host (including container registry)
module containerApps 'core/host/container-apps.bicep' = if (deployApps) {
  name: 'container-apps'
  scope: resourceGroup
  params: {
    name: 'app'
    location: location
    tags: tags
    containerAppsEnvironmentName: '${resourceToken}-containerapps-env'
    containerRegistryName: '${replace(resourceToken, '-', '')}registry'
    logAnalyticsWorkspaceName: monitoring!.outputs.logAnalyticsWorkspaceName
  }
}

var imageContainerEnv = empty(imageContainerName) ? [] : [
  {
    name: 'AZURE_IMAGE_CONTAINER'
    value: imageContainerName
  }
]

// Container app frontend
module aca 'aca.bicep' = if (deployApps) {
  name: 'aca'
  scope: resourceGroup
  params: {
    name: replace('ca-${take(resourceToken, 19)}', '--', '-')
    location: location
    tags: tags
    identityName: '${resourceToken}-id-aca'
    containerAppsEnvironmentName: containerApps!.outputs.environmentName
    containerRegistryName: containerApps!.outputs.registryName
    env: concat([
      {name: 'AZURE_SEARCH_INDEX'
        value: searchIndexName
      }
      {name: 'AZURE_SEARCH_SERVICE'
        value: searchService.outputs.name
      }
      {
        name: 'AZURE_STORAGE_ACCOUNT'
        value: storage.outputs.name
      }
      {
        name: 'RUNNING_IN_PRODUCTION'
        value: 'true'
      }
    ], imageContainerEnv)
    exists: acaExists
  }
}

// Container app for MCP server
module mcp 'aca-mcp.bicep' = if (deployApps) {
  name: 'mcp'
  scope: resourceGroup
  params: {
    name: replace('ca-mcp-${take(resourceToken, 15)}', '--', '-')
    location: location
    tags: tags
    identityName: '${resourceToken}-id-mcp'
    containerAppsEnvironmentName: containerApps!.outputs.environmentName
    containerRegistryName: containerApps!.outputs.registryName
    env: concat([
      {name: 'AZURE_SEARCH_INDEX'
        value: searchIndexName
      }
      {name: 'AZURE_SEARCH_SERVICE'
        value: searchService.outputs.name
      }
      {
        name: 'AZURE_STORAGE_ACCOUNT'
        value: storage.outputs.name
      }
      {
        name: 'RUNNING_IN_PRODUCTION'
        value: 'true'
      }
    ], imageContainerEnv, deployMaiImage ? [
      {
        name: 'AZURE_MAI_ENDPOINT'
        value: 'https://${maiAccountName}.services.ai.azure.com'
      }
      {
        name: 'AZURE_MAI_IMAGE_DEPLOYMENT'
        value: maiImageDeploymentName
      }
    ] : [])
    exists: mcpExists
  }
}

// Frontend reader role to query index data:
module frontendSearchReaderRole 'core/security/role.bicep' = if (deployApps) {
  scope: searchServiceResourceGroup
  name: 'frontend-search-reader-role'
  params: {
    principalId: aca!.outputs.identityPrincipalId
    roleDefinitionId: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
    principalType: 'ServicePrincipal'
  }
}

// MCP server reader role to query index data:
module mcpSearchReaderRole 'core/security/role.bicep' = if (deployApps) {
  scope: searchServiceResourceGroup
  name: 'mcp-search-reader-role'
  params: {
    principalId: mcp!.outputs.identityPrincipalId
    roleDefinitionId: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
    principalType: 'ServicePrincipal'
  }
}

// Frontend blob data reader role to serve images:
module frontendStorageBlobReaderRole 'core/security/role.bicep' = if (deployApps) {
  scope: storageResourceGroup
  name: 'frontend-storage-blob-reader-role'
  params: {
    principalId: aca!.outputs.identityPrincipalId
    roleDefinitionId: '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1' // Storage Blob Data Reader
    principalType: 'ServicePrincipal'
  }
}

// MCP server blob data reader role to download images:
module mcpStorageBlobReaderRole 'core/security/role.bicep' = if (deployApps) {
  scope: storageResourceGroup
  name: 'mcp-storage-blob-reader-role'
  params: {
    principalId: mcp!.outputs.identityPrincipalId
    roleDefinitionId: '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1' // Storage Blob Data Reader
    principalType: 'ServicePrincipal'
  }
}

// Required for local development:
module userSearchReaderRole 'core/security/role.bicep' = {
  scope: searchServiceResourceGroup
  name: 'user-search-reader-role'
  params: {
    principalId: principalId
    roleDefinitionId: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
    principalType: principalType
  }
}

module visionRoleSearchService 'core/security/role.bicep' = {
  scope: computerVisionResourceGroup
  name: 'vision-role-searchservice'
  params: {
    principalId: searchService.outputs.principalId
    roleDefinitionId: 'a97b65f3-24c7-4388-baec-2e87135dc908'
    principalType: 'ServicePrincipal'
  }
}

// Cognitive Services OpenAI User role for search service to call chat completion
module openAiRoleSearchService 'core/security/role.bicep' = {
  scope: openAiResourceGroup
  name: 'openai-role-searchservice'
  params: {
    principalId: searchService.outputs.principalId
    roleDefinitionId: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd' // Cognitive Services OpenAI User
    principalType: 'ServicePrincipal'
  }
}

output AZURE_RESOURCE_GROUP string = resourceGroup.name
output AZURE_TENANT_ID string = tenant().tenantId
output AZURE_SEARCH_SERVICE string = searchService.outputs.name
output AZURE_SEARCH_SERVICE_RESOURCE_GROUP string = searchServiceResourceGroup.name
output AZURE_SEARCH_SERVICE_LOCATION string = searchService.outputs.location
output AZURE_SEARCH_SERVICE_SKU string = searchService.outputs.sku
output AZURE_SEARCH_INDEX string = searchIndexName

output AZURE_STORAGE_ACCOUNT_ID string = storage.outputs.id
output AZURE_STORAGE_ACCOUNT_LOCATION string = storage.outputs.location
output AZURE_STORAGE_ACCOUNT_RESOURCE_GROUP string = storageResourceGroup.name
output AZURE_STORAGE_ACCOUNT string = storage.outputs.name
output AZURE_STORAGE_ACCOUNT_BLOB_URL string = storage.outputs.primaryBlobEndpoint
output AZURE_API_SERVICE_RESOURCE_GROUP string = apiServiceResourceGroup.name
output AZURE_LOG_ANALYTICS string = deployApps ? monitoring!.outputs.logAnalyticsWorkspaceName : ''
output AZURE_APPINSIGHTS string = deployApps ? monitoring!.outputs.applicationInsightsName : ''

output AZURE_COMPUTERVISION_ACCOUNT_URL string = computerVision.outputs.endpoint

output AZURE_OPENAI_CHAT_COMPLETION_URI string = '${openAi.outputs.endpoint}openai/deployments/${chatCompletionDeploymentName}/chat/completions?api-version=2024-02-01'

output AZURE_MAI_SERVICE string = deployMaiImage ? mai!.outputs.name : ''
output AZURE_MAI_RESOURCE_GROUP string = deployMaiImage ? maiResourceGroup.name : ''
output AZURE_MAI_ENDPOINT string = deployMaiImage ? 'https://${maiAccountName}.services.ai.azure.com' : ''
output AZURE_MAI_IMAGE_DEPLOYMENT string = deployMaiImage ? maiImageDeploymentName : ''

output SERVICE_ACA_IDENTITY_PRINCIPAL_ID string = deployApps ? aca!.outputs.identityPrincipalId : ''
output SERVICE_ACA_NAME string = deployApps ? aca!.outputs.name : ''
output SERVICE_ACA_URI string = deployApps ? aca!.outputs.uri : ''
output SERVICE_ACA_IMAGE_NAME string = deployApps ? aca!.outputs.imageName : ''

output SERVICE_MCP_IDENTITY_PRINCIPAL_ID string = deployApps ? mcp!.outputs.identityPrincipalId : ''
output SERVICE_MCP_NAME string = deployApps ? mcp!.outputs.name : ''
output SERVICE_MCP_URI string = deployApps ? mcp!.outputs.uri : ''
output SERVICE_MCP_IMAGE_NAME string = deployApps ? mcp!.outputs.imageName : ''

output AZURE_CONTAINER_ENVIRONMENT_NAME string = deployApps ? containerApps!.outputs.environmentName : ''
output AZURE_CONTAINER_REGISTRY_ENDPOINT string = deployApps ? containerApps!.outputs.registryLoginServer : ''
output AZURE_CONTAINER_REGISTRY_NAME string = deployApps ? containerApps!.outputs.registryName : ''
