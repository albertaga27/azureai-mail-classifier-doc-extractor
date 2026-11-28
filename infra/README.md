# Claims Desk development infrastructure

**Private FNOL, claims and static portal hosting. Provisioning is billable.**

The root [azure.yaml](../azure.yaml) now deploys six independent services, retaining
separate FNOL/claims packages, identities, host storage, state and messaging.

## Complete solution with azd

```text
Browser -> Static Web Apps -> linked Node API -> private FNOL Functions
                                            -> internal claims engine
                                            -> private simulator Functions
Simulator -> private intake -> session Service Bus queue -> claims engine
```

Use a new environment with explicit subscription, tenant and region. After reviewing
the resource/cost/identity plan, record the approvals and prepare current images:

```bash
azd auth login
azd env new claims-desk-dev --subscription "<subscription-id>" --location swedencentral --no-prompt
azd env set AZURE_TENANT_ID "<tenant-id>"
azd env set AZURE_RESOURCE_GROUP rg-claims-desk-dev
azd env set CLAIMS_DESK_ENABLED true
azd env set EMAIL_INTAKE_PUBLIC_API_ENABLED false
azd env set CLAIMS_DESK_IDENTITY_APPROVED true
azd env set CLAIMS_DESK_COST_APPROVED true
node scripts/azd-cloud.mjs identity
node scripts/azd-cloud.mjs images
node scripts/azd-cloud.mjs packages
azd provision --preview --no-prompt
azd up --no-prompt
```

Backend resources default to Sweden Central and the globally delivered static site
to West Europe. Data services, sessions and vault stay private. The Basic registry
uses authenticated public-endpoint pushes/pulls, with admin/anonymous access disabled.
The portal backend requires both its linked-site boundary and reviewer session.
The approval flags record operator intent, not MISE/compliance certification.

The workflow provisions twice intentionally. The first pass creates private
infrastructure and deployment targets. Its hook creates environment-scoped portal
credentials in the private vault and publishes both images through native azd.
The second pass applies image references and OIDC secret references. A manual,
no-ingress VNet job publishes the three hash-verified Function ZIPs through private
SCM endpoints using a separate identity scoped only to those sites. Static hosting
is published only after that job succeeds. Ingress/probes stay on port 8080 in
both passes; bootstrap also uses a pinned minimal image. Tokens stay
server-side. Portal credentials expire after 90 days and require reviewed rotation.

A no-ingress manual job uploads only the hash-verified checked-in synthetic catalog
and evidence using immutable Blob writes. Existing different bytes are never replaced.
Account-scoped Defender for Storage supplies actual scan verdicts; unscanned evidence
remains blocked. No business runs, model calls or fabricated scan tags are seeded.
The engine has a custom tag-read-only role on the claims evidence container to read
those verdicts; it cannot change scan tags. The normal Blob data role alone does
not include tag-read access.

If the approved host package feed works but container package TLS does not, set
`AZD_USE_HOST_PACKAGE_CACHE=true` and optionally `CLAIMS_BUILD_PYTHON` to an approved
Python 3.13 interpreter. The helper populates ignored host caches over verified HTTPS
and mounts them read-only at build time. It does not change TLS, proxies, registries
or organizational package policies. Set `AZD_DOCKER_CONTEXT` only for this workflow
when needed. Install the latest approved Azure Static Web Apps CLI and put `swa` on PATH.

Estimated private development standing costs are USD 950-1,100/month at 730 hours,
plus usage/tax. On 2026-11-11 Service Bus Premium was USD 0.9275/hour, Managed Redis
B0 USD 0.017/hour, and Static Web Apps Standard USD 9/month. Refresh prices, quota,
policy, image security and the actual change preview before provisioning.

The [private deployment parameters](private.bicepparam) define the default resource
group name and region. The reference
[underwriting repository](https://github.com/albertaga27/insurance-agentic-underwriting)
inspired the separated stores, workload identity and Functions deployment structure.
Its resource IDs, hosted agents, tenant settings and policy exceptions are not reused.

## Independent FNOL deployment

**FNOL can be provisioned and published without the claims-management add-ons.**
The FNOL service `backend` remains rooted at `src/backend`. Its dependency file
has no LangGraph/DeepAgents dependencies and
the backend has no imports from `claim_assessment`. The claims workflow reuses
some FNOL library adapters in the other direction; it does not introduce a reverse
runtime dependency or require the FNOL Function App to call the claims engine.

The FNOL foundation module contains one Function App, its dedicated identity, stores,
private network, direct AI services and monitoring. It contains no claims engine
Container App, Service Bus namespace/queue, claims Function App, `CLAIMS_*` settings
or claims database. `Microsoft.App/environments` on the Functions subnet is the
Flex networking delegation, not a deployed claims Container Apps environment.

The claims Docker image and its outstanding image-security checks are unrelated
to this code-based FNOL deployment. Neither Streamlit UI is hosted by this Bicep.
For standalone FNOL, set `CLAIMS_DESK_ENABLED=false` and use `azd provision`
followed by `azd deploy backend`, not the complete-solution `azd up` workflow.
Direct Bicep keeps `enableFullSolution=false` by default. Claims/portal modules
introduce no reverse FNOL runtime dependency; their separate cloud gates still apply.

This is structural and locally tested independence, not proof of live deployment
readiness. API registration/roles, connected deployment access, quota/capacity and
a fresh resource-change preview remain required. Live mailbox intake stays disabled.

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

## Model defaults

| Setting | Default |
|---|---|
| Model/deployment name | `gpt-6-luna` |
| Pinned version | `2026-09-22` |
| Deployment type | `DataZoneStandard` |
| Resource region | `swedencentral` |
| Capacity | 10 model/SKU-specific units; verify quota and unit mapping |
| Version upgrade | `NoAutoUpgrade` |

The [model catalog](https://learn.microsoft.com/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure)
and [regional availability table](https://learn.microsoft.com/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability)
were checked on 2026-11-05. Luna's catalog identifier/version and published
Sweden Central Data Zone/Global availability are verified; subscription quota,
policy, capacity and a real inference call have **not** been revalidated.
The local Azure MCP authentication path currently fails on a cached MSAL response;
that is not evidence that the subscription lacks access or quota.

In the default EU region, `DataZoneStandard` confines inference to Microsoft's
EU data zone, not specifically Sweden. Use the current Microsoft data-zone
definition for compliance review; private endpoints do not themselves determine
inference residency. `GlobalStandard` permits global processing, even when the
OpenAI resource is in Sweden. Changing the resource region can change the selected
data zone; a US-region Data Zone deployment is not an EU deployment.

For azd, [main.parameters.json](main.parameters.json) exposes these optional
environment settings, with the defaults above:

| azd environment setting | Bicep parameter |
|---|---|
| `EMAIL_INTAKE_CHAT_MODEL_NAME` | `chatModelName` |
| `EMAIL_INTAKE_CHAT_MODEL_VERSION` | `chatModelVersion` |
| `EMAIL_INTAKE_CHAT_MODEL_SKU` | `chatModelSku` |

Set `EMAIL_INTAKE_CHAT_MODEL_SKU=GlobalStandard` in the selected azd environment
to explicitly choose global inference. A documented newer alternative is
`gpt-6.1-terra`, version `2026-10-26`; select both name and version together and
repeat target-subscription checks. The catalog name is not `gpt-6-terra`.
Direct Bicep users change the corresponding values in
[private.bicepparam](private.bicepparam). No deployment is executed by changing defaults.

FNOL inference uses Azure's `/openai/v1/` Chat Completions endpoint with strict
structured outputs, `max_completion_tokens=7000`, and no explicit sampling controls.
`AZURE_OPENAI_REASONING_EFFORT` defaults to `none` for extraction; supported reasoning
models can opt into `low`, `medium`, `high` or `xhigh`. Set it to an empty string
to omit that field for an explicitly selected non-reasoning model. Reasoning tokens
share the output cap. Analysis caching includes deployment, endpoint and effort.

The model deployment resource is named after the selected model. Updating an
existing environment creates the new named deployment and points the Function App
at it; incremental deployment does not automatically delete the old model deployment
or reclaim its quota. Review the migration preview and remove an obsolete deployment
only after an independently approved cutover. Previous GPT-4.1 quota/cost/preview
evidence must not be reused to approve this GPT-6 change; reassess quality and latency
with the approved dataset before using live claims data.

## Safe defaults and remaining configuration

The Function App starts in `azure` adapter mode with `EMAIL_INTAKE_SYNTHETIC_ONLY=true`
and `MAILBOX_ENABLED=false`. The Bicep does not start intake or migrate any legacy data.

### Backend cloud test with azd

For standalone FNOL, set `CLAIMS_DESK_ENABLED=false` and deploy only `backend`,
using Flex Consumption OneDeploy with a Linux remote build. Streamlit and the offline demo
are not hosted in Azure. The existing managed-identity deployment storage remains
private; publishing uses the authenticated Function App deployment endpoint.

azd uses [main.parameters.json](main.parameters.json). The standalone private
deployment parameters are deliberately named [private.bicepparam](private.bicepparam):
a matching `main.bicepparam` would take precedence and silently shadow the azd
environment mapping. Do not introduce that conflicting filename.

Use azd 1.32.0 or newer. Sign in, then create an isolated environment with explicit
subscription and region so machine-wide defaults cannot select a different target:

The minimum CLI version is intentional. An older binary can report `azure.yaml`
as invalid when the actual cause is the `requiredVersions.azd` check. Upgrade or
select a compatible CLI; do not lower the manifest requirement to bypass Flex
remote-build support. Packaging cannot be considered verified until this gate passes.

```bash
azd auth login
azd env new "<azd-environment-name>" --subscription "<subscription-id>" \
  --location "<azure-region>" --no-prompt
azd env set AZURE_TENANT_ID "<tenant-id>"
azd env set AZURE_RESOURCE_GROUP "<resource-group-name>"
azd env set CLAIMS_DESK_ENABLED false
```

#### Authentication before provisioning

**The API registration and reviewer authorization are still required by the
current backend, including when using the Node.js portal.** Replacing Streamlit
did not replace the Function App's Easy Auth configuration or the preprovision
guard. Local synthetic testing is the only registration-free mode, and it is not
permitted on an Azure host. The reported deleted registration is unavailable;
do not reuse its identifier or recreate it without separate approval.

An administrator or authorized application owner must provide an approved
single-tenant API registration and service principal, expose the delegated
`access_as_user` scope with v2 access tokens, define `Claims.Reviewer`, assign it
to the test reviewer and require assignment on the API enterprise application.
These are API access requirements, not permissions needed to deploy ARM resources.

The calling application depends on how you will test:

| Setting or requirement | Hosted Node.js portal | Optional CLI/Streamlit test |
|---|---|---|
| `EMAIL_INTAKE_API_CLIENT_ID` | Approved FNOL API Application (client) ID | Same API ID |
| `EMAIL_INTAKE_REVIEW_CLIENT_ID` | Approved portal web client's Application (client) ID | Approved token-acquisition client's ID |
| Delegated scope permission/consent | Portal client is authorized for the API scope | CLI client is authorized for the API scope |
| `Claims.Reviewer` | Assigned to the signed-in person on the API | Same user role |
| Public Function ingress | Keep `false`; portal reaches the private API | `true` only for an approved public test; otherwise use private connectivity |

The current azd parameter mapping supplies **one** allowed caller ID. Do not
paste a comma-separated list into `EMAIL_INTAKE_REVIEW_CLIENT_ID`. Supporting
both callers needs a separately reviewed array configuration. The workload
managed identity's client ID is not a substitute for the portal web-client ID.
Preauthorizing Azure CLI/azd for this API is not required just to run `azd up`;
it was for the older interactive token-testing path.

For standalone FNOL, [create-api-app-registration.sh](../scripts/create-api-app-registration.sh)
creates or updates the dedicated API registration through Azure CLI and Microsoft Graph.
Run it as a user who can register applications and assign app roles. It checks the
signed-in tenant and assigns `Claims.Reviewer` to the signed-in user by default.
Use `--display-name` to choose the registration name or `--reviewer` to assign a
different test reviewer. For a separately hosted portal, pass its approved client ID:

```bash
az login --tenant "<tenant-id>"
sh scripts/create-api-app-registration.sh --azd-env "<azd-environment-name>" \
  --caller-app-id "<approved-portal-web-client-id>"
```

For the optional CLI/Streamlit test, omit `--caller-app-id` to preauthorize Azure CLI
instead. With `--azd-env`, the script sets both client IDs below; it does not change
public access. For the full Claims Desk deployment, use the
[complete solution's identity step](#complete-solution-with-azd) instead.

For a private portal, keep public access disabled. If setting the IDs manually,
store them in the ignored azd environment, not the checked-in parameter file:

```bash
azd env set EMAIL_INTAKE_API_CLIENT_ID "<approved-fnol-api-client-id>"
azd env set EMAIL_INTAKE_REVIEW_CLIENT_ID "<approved-portal-web-client-id>"
azd env set EMAIL_INTAKE_PUBLIC_API_ENABLED false
```

The API registration itself needs no client secret for inbound bearer-token
validation. The **separate confidential portal client** currently requires an
approved server-side credential for browser sign-in; see the post-deployment
checklist below. Do not grant mailbox permissions or change tenant policies.
Neither registration nor `PORTAL_AUTH_APPROVED=true` establishes MISE compliance.
Resolve the security owner's required runtime/version and telemetry evidence
before enabling cloud sign-in.

The [preprovision hook](../scripts/azd-preprovision.sh) requires both valid-format
IDs even with private-only ingress. It does not check whether a registration
exists, has consent/role assignments, or meets policy. Data/telemetry public
access, HTTPS, reviewer authorization and disabled basic publishing credentials
remain unchanged.

Run local checks, review the actual resource-change preview, then provision and
publish only after approval:

```bash
src/backend/.venv/bin/python -m pytest tests -q
src/backend/.venv/bin/pyright --project pyrightconfig.json
azd package backend --no-prompt
azd provision --preview --no-prompt
azd provision --no-prompt
azd deploy backend --no-prompt
```

The preview does not reserve service capacity. Entra permissions, Azure Policy,
regional capacity, quota, private DNS and managed-identity role propagation still
need live verification. `azd up` does not enable mailbox polling. Keep runbooks
with environment-specific scope and validation results in ignored `.azure/`
working state, not in source control. The existing private-network topology has an estimated
USD 115/month networking floor at 730 hours/month, plus usage charges; recheck current
prices before provisioning.

#### After `azd up`: cloud test with the Node.js portal

**This is the alternative manually hosted combined Node portal path.** For the
automated static frontend and both workflows, use
[the full procedure](#complete-solution-with-azd). The manual path uses
`/auth/callback`; linked static hosting uses `/api/auth/callback`. The following
is an onboarding/test checklist, not the current automated deployment command.
Portal cloud infrastructure and its identity integration still need preparation,
validation, cost/security review and separate deployment approval. The image's
unresolved high-severity OS findings remain an unwaived release gate.

1. **Verify the FNOL deployment and outputs.** `azd up` provisions infrastructure
  and publishes the Python backend. A direct Bicep-only deployment does not
  publish application code; arrange the approved code deployment separately.
  For the selected azd environment, read these non-secret values:

  ```bash
  azd env get-value AZURE_RESOURCE_GROUP
  azd env get-value AZURE_FUNCTION_APP_NAME
  azd env get-value EMAIL_INTAKE_API_URL
  ```

  In the Azure portal, verify the Function App has its HTTP, queue and Durable
  functions, successful host startup and the expected managed identity. Confirm
  `EMAIL_INTAKE_MODE=azure`, `EMAIL_INTAKE_SYNTHETIC_ONLY=true` and
  `MAILBOX_ENABLED=false`. Keep API authentication required, with the approved
  API ID/audience, tenant and portal allowed-caller ID. Do not interpret a
  successful ARM deployment as proof of model/OCR, RBAC or workflow readiness.

2. **Prepare the separately deployed portal services.** Use an approved registry
  and the verified portal image, a Container Apps environment with its own
  dedicated VNet subnet, and an approved private TLS Redis session store. Give
  the portal server routes and DNS resolution to the Function private endpoint,
  Redis, and Entra's discovery/token endpoints. Give the app only the permissions
  needed for image pulls and any secret references. Keep the Function, data and
  telemetry endpoints private. Only the portal has approved browser-facing HTTPS
  ingress; set its target port to `8080`, with HTTP disallowed.

3. **Configure the approved portal web client.** This is a server-side **Web**
  application, not a browser SPA registration, despite using React screens.
  Configure the exact redirect URI `https://<portal-host>/auth/callback`. Authorize
  its delegated access to `api://<approved-fnol-api-client-id>/access_as_user`
  and obtain the required consent. The reviewer's `Claims.Reviewer` assignment
  belongs on the API, not merely on the portal. The portal ID must match
  `EMAIL_INTAKE_REVIEW_CLIENT_ID` deployed to the Function's allowed applications.
  If that value changes after provisioning, review and apply the corresponding
  infrastructure update; merely setting an azd variable does not change Azure.

4. **Configure the portal server and deploy an approved revision.** Supply these
  non-secret settings on the Container App, not as `VITE_*` browser variables:

  | Setting | Value |
  |---|---|
  | `HOST` / `PORT` | `0.0.0.0` / `8080` |
  | `PORTAL_ORIGIN` | Exact browser-facing `https://<portal-host>`, without a path |
  | `PORTAL_AUTH_MODE` | `oidc`, only after the actual authentication boundary is approved |
  | `PORTAL_AUTH_APPROVED` | `true` only records that operator approval; it is not a compliance check |
  | `PORTAL_OIDC_ISSUER` | `https://login.microsoftonline.com/<approved-tenant-id>/v2.0` |
  | `PORTAL_OIDC_CLIENT_ID` | Approved portal web-client ID |
  | `PORTAL_FNOL_API_URL` | Exact `EMAIL_INTAKE_API_URL` output; the current FNOL host has no `/api` prefix |
  | `PORTAL_FNOL_SCOPE` | `api://<approved-fnol-api-client-id>/access_as_user` |

  Inject `PORTAL_OIDC_CLIENT_SECRET`, a stable random `PORTAL_SESSION_SECRET`
  of at least 32 characters, and `PORTAL_REDIS_URL` (`rediss://...`) through
  approved secret references. Do not put their values in chat, shell command
  history, image layers or source control. The current OIDC implementation
  expects a client secret; if policy requires certificates, federation or a
  different MISE-approved gateway, adapt and verify that integration first.
  Do not assume Container Apps Easy Auth alone supplies the portal's delegated
  tokens or replaces its current session implementation.

  Leave `PORTAL_CLAIMS_API_URL` and `PORTAL_SIMULATOR_API_URL` unset for this
  FNOL-only test. Do not set `PORTAL_AUTH_MODE=local` or use local fixture tokens
  in Azure. Without approved hosted configuration, keep the portal locked.

5. **Verify access before uploading evidence.** The portal's `/healthz` should
  return `200` with non-sensitive status. A fresh browser's `/api/session`
  should report unauthenticated, and `/api/fnol/cases` should return `401` rather
  than case data. Sign in through the portal with the assigned reviewer and
  confirm the worklist loads without pasting tokens. Through an approved private
  test connection, direct unauthenticated Function requests must be rejected;
  test users without the reviewer role must not receive case data. A public
  browser cannot directly reach a private Function endpoint, which is expected.

6. **Run the synthetic FNOL scenario.** Upload
  [motor-repair.eml](../tests/fixtures/motor-repair.eml), explicitly confirm
  synthetic data, and wait for the real Azure queue/Durable/model/OCR workflow.
  Inspect classification, fields, citations, email/document downloads and audit.
  Submit documentary-sufficiency/policy confirmations only after reviewing the
  evidence and recording a reason; download the resulting versioned handoff.
  Upload [motor-repair-reply.eml](../tests/fixtures/motor-repair-reply.eml) and
  verify that the policy-reference conflict requires review again. Confirm the
  audit uses the signed-in reviewer's identity, not `local-synthetic-reviewer`.
  A handoff is not a registered claim and no customer email is sent.

7. **Inspect failures and evidence of readiness.** Use the approved private
  telemetry path to inspect host/activity failures, poison work, identity-based
  service calls and model/OCR responses. Confirm required MISE key-discovery,
  runtime/version and App ID/instance coverage with the security owner; ordinary
  successful login/Application Insights requests are not that proof. Keep all
  real-data/mailbox enablement gates separate from this synthetic cloud test.

`401` normally points to a missing/expired session or invalid token; `403` can
indicate an unapproved caller, missing reviewer assignment or CSRF/origin failure.
Portal `502` can indicate private DNS/routing, an upstream timeout or an unexpected
backend authentication redirect. Check the responsible layer rather than enabling
public/anonymous access. See the [portal configuration guide](../src/portal/README.md).

#### Optional CLI/Streamlit test instead

This remains a separate backend-only test option, not required for the portal.
Use the approved CLI caller as the one allowed client, arrange private connectivity
or an explicitly approved authenticated public test, then run:

```bash
source src/backend/.venv/bin/activate
export EMAIL_INTAKE_API_URL="$(azd env get-value EMAIL_INTAKE_API_URL)"
streamlit run src/review/streamlit_app.py --server.address 127.0.0.1 \
  --browser.gatherUsageStats false
```

Obtain a short-lived token for the approved API's `access_as_user` scope using
that authorized caller and tenant, then enter it only in the local UI. Do not
paste tokens into chat or logs. Use the same synthetic smoke test above.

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
  and subscription quota**. The default is `gpt-6-luna` / `2026-09-22` with EU
  `DataZoneStandard` in Sweden Central. Published availability and the catalog entry
  are verified, but target-subscription deployability and the new model's extraction
  quality/latency still require fresh validation. See [model defaults](#model-defaults).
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
