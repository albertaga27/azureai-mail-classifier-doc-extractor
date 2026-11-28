# FNOL intake development infrastructure

**Bicep for the FNOL prototype. Provisioning is an explicit, billable action.**

The [private deployment parameters](private.bicepparam) define the default resource
group name and region. The reference
[underwriting repository](https://github.com/albertaga27/insurance-agentic-underwriting)
inspired the separated stores, workload identity and Functions deployment structure.
Its resource IDs, hosted agents, tenant settings and policy exceptions are not reused.

## Resources

- Linux **Functions Flex Consumption**, Python 3.13, 2 GiB instances, on-demand scaling.
- One user-assigned workload identity with roles on the new resources only.
- Separate **StorageV2** accounts:
  - runtime: Durable queues/tables/history, host state and deployment packages;
  - evidence: preserved email/attachments/derived results, `case-work` and its poison queue.
- **Cosmos DB NoSQL serverless**, database `email-intake`, containers `case-data`
  partitioned by `/caseId` and `intake-index` partitioned by `/key`.
- New **Azure OpenAI** and **Document Intelligence** accounts, key authentication disabled.
- Application Insights, Log Analytics, a private Monitor scope and a failure alert.
- A VNet with distinct Flex integration and private-endpoint subnets, NSGs, private
  DNS, and NAT for outbound Entra/Microsoft Graph HTTPS access.
- Private endpoints for the Function API, both Storage accounts, Cosmos, both AI
  accounts and Azure Monitor. API and data/telemetry public access are disabled by
  default. The opt-in cloud-test API setting does not expose data/telemetry services.
- Optional, paid **account-scoped Defender for Storage upload scanning**, not explicitly
  enabled by this template unless selected. Inherited subscription controls are not disabled.

The outbound NAT public IP is **egress only**, not public access to the case API or
documents. This is a dedicated development VNet, not a shared landing zone.

There is no agent framework, Foundry agent resource, AI Search, Kafka, App Service
for the UI, RPA, claim-system integration or automatic customer email sending.
The Streamlit client runs separately as described in [the backend setup](../src/backend/README.md).

## Safe defaults and remaining configuration

The Function App starts in `azure` adapter mode with `EMAIL_INTAKE_SYNTHETIC_ONLY=true`
and `MAILBOX_ENABLED=false`. The Bicep does not start intake or migrate any legacy data.

### Backend cloud test with azd

The root [azure.yaml](../azure.yaml) deploys `src/backend` only, using Flex
Consumption OneDeploy with a Linux remote build. Streamlit and the offline demo
are not hosted in Azure. The existing managed-identity deployment storage remains
private; publishing uses the authenticated Function App deployment endpoint.

azd uses [main.parameters.json](main.parameters.json). The standalone private
deployment parameters are deliberately named [private.bicepparam](private.bicepparam):
a matching `main.bicepparam` would take precedence and silently shadow the azd
environment mapping. Do not introduce that conflicting filename.

Use azd 1.32.0 or newer. Sign in, then create an isolated environment with explicit
subscription and region so machine-wide defaults cannot select a different target:

```bash
azd auth login
azd env new "<azd-environment-name>" --subscription "<subscription-id>" \
  --location "<azure-region>" --no-prompt
azd env set AZURE_TENANT_ID "<tenant-id>"
azd env set AZURE_RESOURCE_GROUP "<resource-group-name>"
```

An administrator or authorized application owner must configure a dedicated
single-tenant Entra API registration and service principal before provisioning:

- Expose a delegated `access_as_user` scope with v2 access tokens.
- Define the user app role `Claims.Reviewer` and assign it to the test reviewer.
- Require assignment on the enterprise application.
- Preauthorize the approved Azure CLI/azd calling application for that API scope.
- Do not create a client secret, grant mailbox permissions or change tenant policies.

[create-api-app-registration.sh](../scripts/create-api-app-registration.sh) applies
exactly these settings through Azure CLI and Microsoft Graph and is safe to re-run.
Run it as a user who can register applications and assign app roles, for example a
Cloud Application Administrator. It refuses to run if Azure CLI is signed in to a
different tenant. By default it preauthorizes Azure CLI and assigns `Claims.Reviewer`
to the signed-in user. Use `--display-name` to choose the registration name or
`--reviewer` to assign a different test reviewer:

```bash
az login --tenant "<tenant-id>"
sh scripts/create-api-app-registration.sh --azd-env "<azd-environment-name>"
```

Store the resulting identifiers only in the ignored environment, not this guide
or the checked-in parameter file. With `--azd-env`, the script sets the two client
IDs below; otherwise set them manually. Public API access remains a separate decision:

```bash
azd env set EMAIL_INTAKE_API_CLIENT_ID "<dedicated-api-client-id>"
azd env set EMAIL_INTAKE_REVIEW_CLIENT_ID "<approved-calling-application-id>"
azd env set EMAIL_INTAKE_PUBLIC_API_ENABLED true
```

`EMAIL_INTAKE_PUBLIC_API_ENABLED` defaults to `false`. Set it to `true` only for an
approved authenticated public test. Bicep also requires configured API
authentication before enabling public ingress. Data/telemetry public access,
HTTPS, role authorization and disabled basic publishing credentials do not change.
The [preprovision hook](../scripts/azd-preprovision.sh) rejects missing context,
placeholder identifiers and invalid access flags before resources are provisioned.

Run local checks, review the actual resource-change preview, then provision and
publish only after approval:

```bash
src/backend/.venv/bin/python -m pytest tests -q
src/backend/.venv/bin/pyright --project pyrightconfig.json
azd package backend --no-prompt
azd provision --preview --no-prompt
azd up --no-prompt
```

The preview does not reserve service capacity. Entra permissions, Azure Policy,
regional capacity, quota, private DNS and managed-identity role propagation still
need live verification. `azd up` does not enable mailbox polling. Keep runbooks
with environment-specific scope and validation results in ignored `.azure/`
working state, not in source control. The existing private-network topology has an estimated
USD 115/month networking floor at 730 hours/month, plus usage charges; recheck current
prices before provisioning.

After deployment, keep review local and point it at the output API:

```bash
source src/backend/.venv/bin/activate
export EMAIL_INTAKE_API_URL="$(azd env get-value EMAIL_INTAKE_API_URL)"
streamlit run src/review/streamlit_app.py --server.address 127.0.0.1 \
  --browser.gatherUsageStats false
```

Obtain a short-lived access token locally for
`api://<dedicated-api-client-id>/access_as_user` using the approved caller and
confirmed tenant, then paste only its token value into the review UI. Do not paste
tokens into chat, commit them or include them in logs. The API should reject
unauthenticated requests; upload only the synthetic fixtures and verify processing
and handler-confirmed handoff before trying any approved real-data workflow.

For code-only redeployment, use `azd deploy backend --no-prompt`. Re-run the preview
before infrastructure changes. Direct Log Analytics queries still require private
connectivity because telemetry remains private.

When testing is finished, review `azd down` carefully: it deletes the dedicated
environment's Azure resources, including synthetic evidence and case state. Run it
only after explicit cleanup approval and verifying the environment/resource group.
Entra application registrations and reviewer assignments are separate from ARM
resources and require separate, explicitly approved cleanup. Deleting the registration
with `az ad app delete --id "<dedicated-api-client-id>"` also deletes its enterprise
application; both remain restorable for 30 days. Scaling to zero alone
does not stop private-endpoint, NAT, IP and DNS charges.

### Additional deployment prerequisites

1. Configure `apiClientId` and `apiAllowedClientIds` using a **dedicated Entra API
   app registration** and explicitly approved caller apps. Direct Bicep users edit
   [the parameter file](private.bicepparam); azd users set the environment values above.
   Require the API's `Claims.Reviewer` role for reviewers; assign that role through Entra.
   No API credential, app registration or tenant-wide permission is created by this template.
   The separate [registration script](../scripts/create-api-app-registration.sh) creates only
   the API registration, its enterprise application and reviewer role assignments.
2. If either API setting is empty, platform authentication still requires authentication
   but has no configured sign-in provider: the API stays locked, not anonymous.
3. Confirm the **model name, version, SKU, regional availability, retirement schedule
   and subscription quota**. The default `gpt-4.1-mini` / `2025-04-14` matches the
   prototype's original deployment convention; availability has **not** been validated
   against your subscription. A newer compatible structured-output model can be configured.
4. Provide existing Azure Monitor action group IDs if you want delivered notifications.
   The alert rule exists without them, but does not email/page anyone by itself.
5. Establish approved private network access: VPN, peering or a deployment/review runner
   connected to this VNet, plus DNS forwarding as appropriate. These connectivity resources
   are not provisioned or inferred. The CIDR must not overlap networks you later connect.

Private endpoints, NAT, private DNS and telemetry have ongoing costs even when Functions
scales to zero. LRS, a single Cosmos region and no always-ready instances are deliberate
development choices, **not a production availability design**.

## Local, no-deploy validation

Run from the repository root:

This requires Azure CLI/Bicep and Checkov. If Checkov is not on your PATH, replace
`checkov` below with `uvx checkov`; it is intentionally not a backend runtime dependency.

```bash
az bicep build --file infra/main.bicep --outfile /tmp/fnol-main.json
az bicep build-params --file infra/private.bicepparam --outfile /tmp/fnol-parameters.json
checkov -d infra --framework bicep --skip-download --compact
src/backend/.venv/bin/python -m pytest tests -q
src/backend/.venv/bin/pyright --project pyrightconfig.json
```

Compilation and static checks do not establish subscription quota, policy compliance,
DNS reachability or live model/Graph/Cosmos readiness. Run cloud preflight and review
the actual resource-change preview separately before approving a deployment.

### Static scanner exceptions

Checkov's legacy Web App checks misclassify `authsettingsV2` as a standalone Web App
and do not understand several Flex-specific settings or the storage loop. Suppressions
are **on the affected resource only**, with reasons in the source, not global skips:

| Checks | Disposition |
|---|---|
| `CKV_AZURE_35` | Loop parser false positive. The literal `networkAcls.defaultAction=Deny` and public access disabled are checked in the compiled ARM contract tests. |
| `CKV_AZURE_13`, `CKV_AZURE_222` on the auth child | V2 authentication and parent-site private access are explicitly checked in the compiled contract tests. |
| `CKV_AZURE_63`, `65`, `66`, `80`, `88` on the auth child | Legacy HTTP/file tracing, .NET and Azure Files checks do not describe this Python/Flex auth configuration. Workspace diagnostics and Blob package deployment are configured instead. |
| `CKV_AZURE_206`, `225`, `212` | Approved development LRS, non-zone-redundant and scale-to-zero availability tradeoffs. |
| `CKV_AZURE_17`, `213` | Entra/private-network reviewer authentication and platform-managed Flex health; no new mTLS workflow or anonymous case-health endpoint is invented merely to pass a Web App check. |

An exception is not a claim that the corresponding production control exists. Reassess
these choices before a production deployment.

## Provisioning and publishing later

Only after a separate deployment approval:

1. Select the correct Azure tenant/subscription. The deployer needs permissions to create
   a resource group and resources, create role assignments and assign the workload identity.
   Register the required providers, including `Microsoft.App` for the Flex delegation.
2. Populate the API/model/action-group parameters and check the target subscription's
   service availability, quota, network CIDR and policy requirements.
3. Run subscription-scope validation/what-if against [main.bicep](main.bicep) and
   [private.bicepparam](private.bicepparam). Confirm the preview creates only this new footprint.
4. Provision incrementally; never use a complete-mode deployment against a shared group.
5. From a private-connected deployment runner, publish **`src/backend`**, not the
   repository root or archived demo, using Flex **OneDeploy** with Python dependencies built for Linux.
   Basic FTP/SCM publishing credentials are disabled; use an Entra-authenticated deployment.
6. Allow RBAC propagation, then verify the role-protected API, private DNS, Storage
   queues/tables, Cosmos transactional batches, model deployment and OCR operation polling
   with synthetic fixtures. Confirm actual telemetry ingestion and poison-work alerting.

The template outputs resource IDs, the workload identity IDs and endpoints, not service
keys or secrets. The Function App deploys **infrastructure only** until its application
package is published.

## Before live mailbox intake

### Grant scoped mailbox access

After provisioning, [grant-mailbox-access.ps1](../scripts/grant-mailbox-access.ps1)
reads the subscription, tenant and Function App from the azd environment you
specify with `-EnvironmentName`. There is no default target.
It resolves the attached managed identity and checks that `AZURE_CLIENT_ID` selects
it and `MAILBOX_ENABLED=false`. It does not use the reviewer API registration.
Run from the repository root with PowerShell 7.2 or newer and Azure CLI signed in:

```powershell
# Read-only: retrieve the actual client ID and principal ID, without Exchange login.
pwsh -File scripts/grant-mailbox-access.ps1 `
  -EnvironmentName "<azd-environment-name>" -Mailbox "<shared-mailbox-primary-smtp>"

# Install once if missing, inside PowerShell.
Install-Module ExchangeOnlineManagement -Scope CurrentUser

# Changes Exchange permissions; sign in as an authorized Exchange administrator.
pwsh -File scripts/grant-mailbox-access.ps1 `
  -EnvironmentName "<azd-environment-name>" -Mailbox "<shared-mailbox-primary-smtp>" `
  -AdminUpn "<exchange-admin-upn>" -DeniedMailbox "<another-existing-mailbox>" -Apply
```

The apply mode requires Exchange Organization Management/delegated role-assignment
permissions. Add `-Device` if browser sign-in is unavailable; both sign-in modes
explicitly target the deployment tenant. It verifies the connected tenant and exact scope membership, creates
the Exchange service-principal reference and scoped `Application Mail.Read` assignment,
then tests both the allowed and denied mailboxes. Matching grants are reused on rerun;
conflicting scopes or Exchange roles cause an error, not an overwrite.
For this dedicated identity, **any existing Entra application-role grant** causes an
error requiring administrator review: Entra grants are additive and may bypass the scope.
Azure resource RBAC assignments are unaffected. No secrets, Entra API permissions or
mailbox app settings are created or changed.

The script also checks `(Get-OrganizationConfig).IsDehydrated` before changing any
Exchange objects. If it is `True`, an administrator must approve the one-time
organization-wide customization prerequisite. The script never enables it automatically.
In an Exchange Online PowerShell connection to the deployment tenant, run:

```powershell
if ((Get-OrganizationConfig).IsDehydrated) {
    Enable-OrganizationCustomization -Confirm
}
Get-OrganizationConfig | Select-Object IsDehydrated
```

Wait until `IsDehydrated` is `False`, disconnect, then rerun the grant script.
If a previous attempt already created the Exchange service-principal reference,
the rerun reuses it. This prerequisite does not itself grant mailbox access. See
[Enable-OrganizationCustomization](https://learn.microsoft.com/powershell/module/exchangepowershell/enable-organizationcustomization).

Exchange's test bypasses permission caches. Allow 30 minutes to 2 hours, then verify
real Microsoft Graph access from the deployed managed identity before enabling polling.
If apply fails partway through, inspect the reported objects; the script does not
automatically remove grants. See
[Exchange RBAC for Applications](https://learn.microsoft.com/exchange/permissions-exo/application-rbac).

### Remaining safeguards

- Approve the actual field/document rules, privacy/retention controls and operational owner.
- Grant **mailbox-scoped read access** to the workload identity through the approved
  Graph/Exchange administration process. Bicep does not grant tenant-wide `Mail.*` access.
- Enable the evidence account's scanning option and verify clean, malicious, missing and
  over-cap verdict handling with the private-network deployment. The app blocks files
  without a clean verdict; enabling the plan alone is not proof scanning works.
- Turn off synthetic-only mode, configure the approved mailbox/folder and an explicit
  timezone-aware `MAILBOX_CUTOVER_UTC`, then explicitly enable `MAILBOX_ENABLED`.
- Configure alert recipients, poison-work replay procedures, retention and restore tests.

See [the backend README](../src/backend/README.md) for application configuration,
local fixtures and limits. Real mailbox intake, Azure deployment and customer-system
registration remain outside the actions performed so far.
