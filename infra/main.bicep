// BUCreditTransfer: one Linux App Service running the .NET 8 worker with its small status page.
// Deployed by azure-pipelines.yml into the existing resource group. The database (Azure SQL "credittransferv1") already exists and is not touched here.
// Secrets are NOT in this file: the pipeline sets them as app settings from the variable group.

@description('Globally unique app name. The site is https://<name>.azurewebsites.net')
param webAppName string

@description('Region of the plan. Defaults to the resource group region.')
param location string = resourceGroup().location

@description('App Service plan size. B1 is the smallest plan that supports Always On, which the background worker needs.')
param skuName string = 'B1'

@description('Run the live mail loop (reads the Gmail mailbox, sends mail, reminders). Leave false until the worker on your own machine is stopped.')
param runMailLoop bool = false

var planName = '${webAppName}-plan'

resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: planName
  location: location
  kind: 'linux'
  sku: {
    name: skuName
  }
  properties: {
    reserved: true
  }
}

resource app 'Microsoft.Web/sites@2023-12-01' = {
  name: webAppName
  location: location
  kind: 'app,linux'
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'DOTNETCORE|8.0'
      alwaysOn: true
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      http20Enabled: true
      appCommandLine: 'dotnet TransferAgent.Worker.dll'
      appSettings: [
        { name: 'ASPNETCORE_ENVIRONMENT', value: 'Production' }
        { name: 'DOTNET_ENVIRONMENT', value: 'Production' }
        { name: 'Web__Enabled', value: 'true' }
        { name: 'Worker__RunMailLoop', value: string(runMailLoop) }
        // attachments are kept on the app's persistent /home volume
        { name: 'Storage__Root', value: '/home/storage' }
      ]
    }
  }
}

output webAppName string = app.name
output defaultHostName string = app.properties.defaultHostName
output url string = 'https://${app.properties.defaultHostName}/BUCreditTransfer'
