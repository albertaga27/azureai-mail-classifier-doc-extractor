#Requires -Version 7.2
<#
.SYNOPSIS
Resolve the deployed workload identity, then optionally grant single-mailbox read access.
.DESCRIPTION
Without -Apply, only reads Azure configuration. With -Apply, requires the
ExchangeOnlineManagement module and an Exchange administrator. Uses Exchange RBAC,
not Entra Mail.Read consent. Does not enable mailbox polling or create credentials.
Run in a fresh PowerShell process. Existing conflicting grants are never removed.
Use -Device for browser-independent device-code sign-in to the deployment tenant.
.EXAMPLE
pwsh -File scripts/grant-mailbox-access.ps1 -EnvironmentName "<azd-environment-name>" -Mailbox claims@example.com
.EXAMPLE
pwsh -File scripts/grant-mailbox-access.ps1 -EnvironmentName "<azd-environment-name>" -Mailbox claims@example.com -Apply -AdminUpn admin@example.com -DeniedMailbox other@example.com
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateNotNullOrEmpty()]
    [string]$EnvironmentName,

    [Parameter(Mandatory)]
    [ValidatePattern('^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')]
    [string]$Mailbox,

    [string]$AdminUpn,

    [ValidatePattern('^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')]
    [string]$DeniedMailbox,

    [switch]$Apply,

    [switch]$Device
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent

function Get-EnvironmentValue([string]$Name) {
    $value = & azd env get-value $Name --environment $EnvironmentName --cwd $root
    if ($LASTEXITCODE -ne 0 -or -not $value) {
        throw "Cannot read $Name from azd environment '$EnvironmentName'."
    }
    return ($value -join "`n").Trim()
}

function Invoke-AzJson([string[]]$Arguments) {
    $json = & az @Arguments --only-show-errors --output json
    if ($LASTEXITCODE -ne 0) {
        throw "Azure CLI failed: az $($Arguments -join ' ')"
    }
    return ($json -join "`n" | ConvertFrom-Json)
}

function Assert-SingleMailboxScope([string]$Filter) {
    $members = @(Get-Recipient -RecipientPreviewFilter $Filter -ResultSize Unlimited)
    if ($members.Count -ne 1 -or [string]$members[0].PrimarySmtpAddress -ne $Mailbox) {
        throw 'Scope must resolve to exactly the requested mailbox. No role will be granted.'
    }
}

if ($Apply -and (-not $AdminUpn -or -not $DeniedMailbox)) {
    throw '-Apply requires -AdminUpn and -DeniedMailbox (another existing mailbox).'
}
if ($DeniedMailbox -and $DeniedMailbox -eq $Mailbox) {
    throw '-DeniedMailbox must be different from -Mailbox.'
}

$subscriptionId = [guid](Get-EnvironmentValue 'AZURE_SUBSCRIPTION_ID')
$tenantId = [guid](Get-EnvironmentValue 'AZURE_TENANT_ID')
$resourceGroup = Get-EnvironmentValue 'AZURE_RESOURCE_GROUP'
$functionName = Get-EnvironmentValue 'AZURE_FUNCTION_APP_NAME'
$account = Invoke-AzJson @('account', 'show', '--subscription', "$subscriptionId")
if ([guid]$account.tenantId -ne $tenantId) {
    throw "Azure CLI tenant mismatch. Run az login --tenant $tenantId."
}
$target = @('--subscription', "$subscriptionId", '--resource-group', $resourceGroup, '--name', $functionName)
$attached = Invoke-AzJson (@('functionapp', 'identity', 'show') + $target)
if ($null -eq $attached.userAssignedIdentities) {
    throw 'The Function App has no user-assigned identity.'
}
$identities = @($attached.userAssignedIdentities.PSObject.Properties)
if ($identities.Count -ne 1) {
    throw 'Expected exactly one user-assigned identity on this Function App.'
}
$identity = Invoke-AzJson @('identity', 'show', '--ids', $identities[0].Name, '--subscription', "$subscriptionId")
$clientId = [guid]$identity.clientId
$principalId = [guid]$identity.principalId
if ([guid]$identity.tenantId -ne $tenantId -or $clientId -eq [guid]::Empty -or $principalId -eq [guid]::Empty) {
    throw 'Managed identity tenant or identifiers are invalid.'
}
$settings = @(Invoke-AzJson (@('functionapp', 'config', 'appsettings', 'list') + $target +
    @('--query', "[?name=='AZURE_CLIENT_ID' || name=='MAILBOX_ENABLED']")))
$configuredClient = @($settings | Where-Object name -eq 'AZURE_CLIENT_ID')
if ($configuredClient.Count -ne 1 -or [string]$configuredClient[0].value -ne "$clientId") {
    throw 'AZURE_CLIENT_ID does not select the attached managed identity.'
}
$polling = @($settings | Where-Object name -eq 'MAILBOX_ENABLED')
if ($polling.Count -ne 1 -or [string]$polling[0].value -ne 'false') {
    throw 'Keep MAILBOX_ENABLED=false while configuring and validating mailbox permissions.'
}

[pscustomobject]@{
    Environment = $EnvironmentName
    TenantId = $tenantId
    FunctionApp = $functionName
    IdentityName = $identity.name
    ClientId = $clientId
    PrincipalId = $principalId
    Mailbox = $Mailbox
} | Format-List | Out-Host

if (-not $Apply) {
    Write-Host 'Read-only discovery complete. No Exchange permissions changed. Use -Apply to grant access.'
    return
}

# This dedicated identity should not have any Entra application-role grants.
# Azure resource RBAC assignments are separate and are not affected by this check.
$grants = Invoke-AzJson @('rest', '--method', 'get', '--uri',
    "https://graph.microsoft.com/v1.0/servicePrincipals/$principalId/appRoleAssignments")
if (@($grants.value).Count -gt 0 -or $grants.PSObject.Properties['@odata.nextLink']) {
    throw 'Existing Entra application-role grants require administrator review; they may bypass mailbox scoping.'
}

Import-Module ExchangeOnlineManagement -MinimumVersion 3.0.0 -ErrorAction Stop
if (@(Get-ConnectionInformation).Count -gt 0) {
    throw 'Run in a fresh pwsh process without existing Exchange connections.'
}
Connect-ExchangeOnline -UserPrincipalName $AdminUpn -ShowBanner:$false -Device:$Device `
    -AzureADAuthorizationEndpointUri "https://login.microsoftonline.com/$tenantId"
try {
    $connections = @(Get-ConnectionInformation)
    if ($connections.Count -ne 1 -or [guid]$connections[0].TenantID -ne $tenantId -or
        $connections[0].State -ne 'Connected') {
        throw 'Exchange connection does not match the deployment tenant.'
    }
    $organization = Get-OrganizationConfig
    if ([string]$organization.IsDehydrated -ne 'False') {
        throw 'Exchange organization customization is not enabled. An administrator must approve and run Enable-OrganizationCustomization once, verify Get-OrganizationConfig reports IsDehydrated=False, then rerun this script. No Exchange objects were changed by this run.'
    }
    $recipient = Get-Mailbox -Identity $Mailbox
    if ([string]$recipient.PrimarySmtpAddress -ne $Mailbox -or
        [string]$recipient.RecipientTypeDetails -ne 'SharedMailbox') {
        throw '-Mailbox must be the primary SMTP address of an existing shared mailbox.'
    }
    $denied = Get-Mailbox -Identity $DeniedMailbox
    if ([string]$denied.PrimarySmtpAddress -eq $Mailbox) {
        throw '-DeniedMailbox resolves to the target mailbox.'
    }

    $scopeName = "FNOL-MailRead-$principalId"
    $filter = "PrimarySmtpAddress -eq '$Mailbox'"
    Assert-SingleMailboxScope $filter
    $scopes = @(Get-ManagementScope | Where-Object Name -eq $scopeName)
    if ($scopes.Count -gt 1) {
        throw "Ambiguous scope: $scopeName."
    }
    if ($scopes.Count -eq 1) {
        # Exchange may wrap the saved OPATH expression in parentheses.
        if (($scopes[0].RecipientFilter -replace '[()\s]', '') -ne ($filter -replace '[()\s]', '')) {
            throw "Existing scope '$scopeName' differs. Review it manually; it will not be overwritten."
        }
        Assert-SingleMailboxScope $scopes[0].RecipientFilter
    }

    $principals = @(Get-ServicePrincipal | Where-Object ObjectId -eq "$principalId")
    if ($principals.Count -gt 1 -or ($principals.Count -eq 1 -and [string]$principals[0].AppId -ne "$clientId")) {
        throw 'Existing Exchange service principal does not match the managed identity.'
    }
    $existingRoles = @()
    if ($principals.Count -eq 1) {
        $existingRoles = @(Test-ServicePrincipalAuthorization -Identity "$principalId")
        $unexpected = @($existingRoles | Where-Object {
            $_.RoleName -ne 'Application Mail.Read' -or $_.AllowedResourceScope -ne $scopeName
        })
        if ($unexpected.Count -gt 0) {
            throw 'Existing Exchange application roles conflict with this single-mailbox grant. Review them manually.'
        }
    }

    if ($principals.Count -eq 0) {
        New-ServicePrincipal -AppId "$clientId" -ObjectId "$principalId" -DisplayName $identity.name | Out-Null
    }
    if ($scopes.Count -eq 0) {
        New-ManagementScope -Name $scopeName -RecipientRestrictionFilter $filter | Out-Null
    }
    $savedScope = Get-ManagementScope -Identity $scopeName
    Assert-SingleMailboxScope $savedScope.RecipientFilter
    if ($existingRoles.Count -eq 0) {
        New-ManagementRoleAssignment -Name $scopeName -Role 'Application Mail.Read' `
            -App "$principalId" -CustomResourceScope $scopeName | Out-Null
    }

    $allowedResults = @(Test-ServicePrincipalAuthorization -Identity "$principalId" -Resource $Mailbox)
    $deniedResults = @(Test-ServicePrincipalAuthorization -Identity "$principalId" -Resource $DeniedMailbox)
    $allowedResults | Format-Table | Out-Host
    $deniedResults | Format-Table | Out-Host
    $allowedRead = @($allowedResults | Where-Object {
        $_.RoleName -eq 'Application Mail.Read' -and [string]$_.InScope -eq 'True'
    })
    if ($allowedRead.Count -eq 0 -or $deniedResults.Count -eq 0 -or
        @($deniedResults | Where-Object { [string]$_.InScope -ne 'False' }).Count -gt 0) {
        throw 'RBAC verification failed. Keep polling disabled and review the assignments; no automatic rollback was attempted.'
    }
    Write-Host 'Exchange RBAC checks passed: target allowed, other mailbox denied.'
    Write-Host 'Allow 30 minutes to 2 hours for caching, then test actual Graph access using the managed identity.'
}
finally {
    Disconnect-ExchangeOnline -Confirm:$false
}
