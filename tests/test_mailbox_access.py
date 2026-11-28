import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not PWSH, reason="PowerShell 7 is required")

# These fakes run the real script without Azure/Exchange access or installed modules.
HARNESS = r"""
$ErrorActionPreference = 'Stop'
$state = Get-Content $env:TEST_STATE | ConvertFrom-Json -AsHashtable
function azd {
    $global:LASTEXITCODE = 0
    $state.environment[$args[2]]
}
function az {
    $global:LASTEXITCODE = 0
    $command = $args -join ' '
    if ($command.StartsWith('account show ')) {
        @{tenantId = $state.azureTenant} | ConvertTo-Json
    } elseif ($command.StartsWith('functionapp identity show ')) {
        @{userAssignedIdentities = @{ '/identity/resource/id' = @{} }} | ConvertTo-Json
    } elseif ($command.StartsWith('identity show ')) {
        $state.identity | ConvertTo-Json
    } elseif ($command.StartsWith('functionapp config appsettings list ')) {
        @(@{name='AZURE_CLIENT_ID';value=$state.selectedClient},
          @{name='MAILBOX_ENABLED';value='false'}) | ConvertTo-Json
    } elseif ($command.StartsWith('rest --method get ')) {
        @{value = $state.entraGrants} | ConvertTo-Json -Depth 5
    } else { throw "Unexpected Azure command: $command" }
}
function Import-Module { param($Name, $MinimumVersion, $ErrorAction) }
function Get-ConnectionInformation {
    if ($state.connected) {
        [pscustomobject]@{TenantID=$state.exchangeTenant;State='Connected'}
    }
}
function Connect-ExchangeOnline {
    param($UserPrincipalName, $ShowBanner, [switch]$Device, $AzureADAuthorizationEndpointUri)
    $state.device = [bool]$Device
    $state.authority = $AzureADAuthorizationEndpointUri
    $state.connected = $true
}
function Disconnect-ExchangeOnline {
    param($Confirm)
    $state.connected = $false
}
function Get-OrganizationConfig {
    [pscustomobject]@{IsDehydrated=$state.dehydrated}
}
function Get-Mailbox {
    param($Identity)
    [pscustomobject]@{PrimarySmtpAddress=$Identity;RecipientTypeDetails='SharedMailbox'}
}
function Get-Recipient {
    param($RecipientPreviewFilter, $ResultSize)
    [pscustomobject]@{PrimarySmtpAddress='claims@example.com'}
    if ($state.broadScope) { [pscustomobject]@{PrimarySmtpAddress='other@example.com'} }
}
function Get-ManagementScope {
    param($Identity)
    if ($state.scope) { [pscustomobject]$state.scope }
}
function New-ManagementScope {
    param($Name, $RecipientRestrictionFilter)
    $state.mutations += 'scope'
    $state.scope = @{Name=$Name;RecipientFilter="($RecipientRestrictionFilter)"}
}
function Get-ServicePrincipal {
    if ($state.principal) {
        [pscustomobject]@{ObjectId=$state.identity.principalId;AppId=$state.identity.clientId}
    }
}
function New-ServicePrincipal {
    param($AppId, $ObjectId, $DisplayName)
    if ($AppId -ne $state.identity.clientId -or $ObjectId -ne $state.identity.principalId) {
        throw 'Wrong identity granted access'
    }
    $state.mutations += 'principal'
    $state.principal = $true
}
function New-ManagementRoleAssignment {
    param($Name, $Role, $App, $CustomResourceScope)
    if ($Role -ne 'Application Mail.Read' -or $App -ne $state.identity.principalId -or
        $CustomResourceScope -ne $state.scope.Name) { throw 'Wrong role or scope' }
    $state.mutations += 'role'
    $state.roles += @{RoleName=$Role;AllowedResourceScope=$CustomResourceScope}
}
function Test-ServicePrincipalAuthorization {
    param($Identity, $Resource)
    foreach ($role in $state.roles) {
        $inScope = if (-not $Resource) { 'Not Run' }
            elseif ($Resource -eq 'claims@example.com') { $true }
            else { $state.allowDenied }
        [pscustomobject]@{
            RoleName=$role.RoleName
            AllowedResourceScope=$role.AllowedResourceScope
            InScope=$inScope
        }
    }
}
$failed = $false
try {
    $parameters = @{EnvironmentName='test-env';Mailbox='claims@example.com'}
    $parameters.Device = $env:TEST_DEVICE -eq 'true'
    if ($env:TEST_APPLY -eq 'true') {
        $parameters.Apply = $true
        $parameters.AdminUpn = 'admin@example.com'
        $parameters.DeniedMailbox = $state.deniedMailbox
    }
    & $env:TEST_SCRIPT @parameters
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    $failed = $true
} finally {
    $state | ConvertTo-Json -Depth 10 | Set-Content $env:TEST_STATE
}
if ($failed) { exit 1 }
"""


@pytest.fixture
def mailbox_runner(tmp_path):
    tenant = "11111111-1111-1111-1111-111111111111"
    client = "22222222-2222-2222-2222-222222222222"
    principal = "33333333-3333-3333-3333-333333333333"
    state = {
        "environment": {
            "AZURE_SUBSCRIPTION_ID": "44444444-4444-4444-4444-444444444444",
            "AZURE_TENANT_ID": tenant,
            "AZURE_RESOURCE_GROUP": "rg-test",
            "AZURE_FUNCTION_APP_NAME": "func-test",
        },
        "azureTenant": tenant,
        "exchangeTenant": tenant,
        "identity": {"name": "id-test", "clientId": client, "principalId": principal, "tenantId": tenant},
        "selectedClient": client,
        "entraGrants": [],
        "connected": False,
        "dehydrated": False,
        "broadScope": False,
        "scope": None,
        "principal": False,
        "roles": [],
        "mutations": [],
        "allowDenied": False,
        "deniedMailbox": "other@example.com",
    }
    harness = tmp_path / "harness.ps1"
    harness.write_text(HARNESS)
    state_file = tmp_path / "state.json"

    def run(apply=True, device=False):
        state_file.write_text(json.dumps(state))
        result = subprocess.run(
            [PWSH, "-NoProfile", "-NonInteractive", "-File", str(harness)],
            env={
                **os.environ,
                "TEST_STATE": str(state_file),
                "TEST_SCRIPT": str(ROOT / "scripts/grant-mailbox-access.ps1"),
                "TEST_APPLY": str(apply).lower(),
                "TEST_DEVICE": str(device).lower(),
            },
            capture_output=True, text=True, timeout=30,
        )
        state.update(json.loads(state_file.read_text(encoding="utf-8-sig")))
        return result

    return state, run


def test_mailbox_discovery_does_not_connect_or_grant(mailbox_runner):
    state, run = mailbox_runner
    result = run(apply=False)
    assert result.returncode == 0, result.stderr
    assert state["identity"]["clientId"] in result.stdout
    assert "Read-only discovery complete" in result.stdout
    assert not state["mutations"]
    assert not state["connected"]


def test_mailbox_grant_and_rerun_preserve_single_scoped_assignment(mailbox_runner):
    state, run = mailbox_runner
    result = run()
    assert result.returncode == 0, result.stderr
    assert state["mutations"] == ["principal", "scope", "role"]
    assert "target allowed, other mailbox denied" in result.stdout
    assert not state["connected"]
    state["mutations"] = []
    result = run()
    assert result.returncode == 0, result.stderr
    assert state["mutations"] == []
    assert len(state["roles"]) == 1


@pytest.mark.parametrize("device", [False, True])
def test_mailbox_sign_in_targets_deployment_tenant(mailbox_runner, device):
    state, run = mailbox_runner
    result = run(device=device)
    assert result.returncode == 0, result.stderr
    assert state["device"] is device
    assert state["authority"] == f"https://login.microsoftonline.com/{state['environment']['AZURE_TENANT_ID']}"


def test_mailbox_grant_recovers_after_customization_with_existing_principal(mailbox_runner):
    state, run = mailbox_runner
    state["principal"] = True
    state["dehydrated"] = True
    result = run()
    assert result.returncode != 0
    assert "Enable-OrganizationCustomization" in result.stderr
    assert state["mutations"] == []
    state["dehydrated"] = False
    result = run()
    assert result.returncode == 0, result.stderr
    assert state["mutations"] == ["scope", "role"]


@pytest.mark.parametrize(("change", "error"), [
    ({"azureTenant": "55555555-5555-5555-5555-555555555555"}, "Azure CLI tenant mismatch"),
    ({"exchangeTenant": "55555555-5555-5555-5555-555555555555"}, "Exchange connection"),
    ({"dehydrated": True}, "Enable-OrganizationCustomization"),
    ({"selectedClient": "55555555-5555-5555-5555-555555555555"}, "AZURE_CLIENT_ID"),
    ({"entraGrants": [{"appRoleId": "existing-role"}]}, "Existing Entra application-role"),
    ({"broadScope": True}, "exactly the requested mailbox"),
    ({"deniedMailbox": "claims@example.com"}, "must be different"),
    ({"principal": True, "roles": [
        {"RoleName": "Application Mail.Read", "AllowedResourceScope": "Organization"},
    ]}, "Existing Exchange application roles"),
])
def test_mailbox_guards_prevent_mutations(mailbox_runner, change, error):
    state, run = mailbox_runner
    state.update(change)
    result = run()
    assert result.returncode != 0
    assert error in result.stderr
    assert state["mutations"] == []
    assert not state["connected"]


def test_mailbox_existing_scope_is_not_overwritten(mailbox_runner):
    state, run = mailbox_runner
    state["scope"] = {
        "Name": f"FNOL-MailRead-{state['identity']['principalId']}",
        "RecipientFilter": "RecipientTypeDetails -eq 'SharedMailbox'",
    }
    result = run()
    assert result.returncode != 0
    assert "will not be overwritten" in result.stderr
    assert state["mutations"] == []


def test_mailbox_negative_test_failure_is_not_reported_as_success(mailbox_runner):
    state, run = mailbox_runner
    state["allowDenied"] = True
    result = run()
    assert result.returncode != 0
    assert "RBAC verification failed" in result.stderr
    assert "checks passed" not in result.stdout
    assert not state["connected"]
