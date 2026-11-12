# Claims Desk portal

React/TypeScript screens on Azure Static Web Apps and a linked Node.js 24 backend.
A combined non-root container remains available for local/manual hosting.
The portal replaces the need to run the Streamlit reviewers,
but leaves those clients available. Python processing and existing API contracts
are unchanged. There is no AI gateway or claim-system write-back.

```text
Browser -> Node portal /api/fnol/* -> private FNOL Function API
                       /api/claims/* -> private claims FastAPI engine
                       /api/simulator/* -> optional simulator Function API
```

Only the static frontend and its linked backend need browser-facing ingress. The server needs VNet routes and
private DNS for the APIs; the browser never connects to those private addresses.
FNOL works without claims or simulator configuration. Claims can also run without
FNOL. Root azd/Bicep now provisions the static frontend, linked backend, private
sessions, registry, Container Apps environment and both processing workflows.

See [the full azd procedure](../../infra/README.md#complete-solution-with-azd).
Static hosting excludes `/api/*` from SPA fallback. Hosted sign-in/callback/logout
use `PORTAL_AUTH_BASE_PATH=/api/auth`; browser links follow session metadata.
The API container uses `PORTAL_SERVE_STATIC=false`, with no frontend assets.
Tokens and upstream URLs stay server-side.

## Local synthetic preview

Start the existing loopback FNOL API and fixture worker using the
[backend quickstart](../backend/README.md#run-locally-without-azure-or-mailbox-access).
For optional assessments, start the loopback claims `all` API and its synthetic
worker using the [claims quickstart](../claims/README.md#run-locally).
Neither Streamlit client is required.

From the repository root, with Node.js 24:

```bash
npm ci --prefix src/portal
npm --prefix src/portal run build
PORTAL_AUTH_MODE=local \
PORTAL_ORIGIN=http://127.0.0.1:3000 \
PORTAL_FNOL_API_URL=http://127.0.0.1:8000 \
PORTAL_CLAIMS_API_URL=http://127.0.0.1:8001 \
PORTAL_SIMULATOR_API_URL=http://127.0.0.1:8001 \
npm --prefix src/portal start
```

Open http://127.0.0.1:3000. Omit the claims/simulator variables to use only FNOL.
Use the checked-in synthetic `.eml` fixtures and simulator catalog, never customer
data. Local mode uses the backend's synthetic reviewer identity; it is not named
user authentication or an Azure service emulator. It refuses to start on an Azure
host, binds loopback by default and checks the actual socket and configured Host.
No proxy identity headers are fabricated or trusted.

The Node process reads only its optional ignored `src/portal/.env` when started
through npm. It does not load the repository's private root environment file.
Rebuild after frontend edits; restarting Node alone does not compile React.

For a token-protected local Durable/claims API, put its token in the appropriate
`PORTAL_FNOL_LOCAL_TOKEN`, `PORTAL_CLAIMS_LOCAL_TOKEN` or
`PORTAL_SIMULATOR_LOCAL_TOKEN` server environment variable (minimum 32 characters).
Tokens are not returned to the browser. Loopback FNOL without Durable needs no token.

## Review workflows

- FNOL: paginated/status-filtered worklist, synthetic upload, field candidates and
  citations, preserved email and document downloads, history/audit, corrections,
  classification, documentary sufficiency, policy match, assignment and retry.
- Claims: paginated runs, opt-in simulator scenarios, recommendations/citations,
  source documents, specialist findings, limitations, JSON/Markdown exports and
  complete approve/edit/reject review with required reasons.
- Submissions retain expected case/bundle revisions. Identical retries in the same
  browser page reuse command IDs; backend stale/conflict responses remain errors.
  Superseded assessments cannot be reviewed. Review does not execute recommendations.

## Container

Build using this directory as the context, not the repository root:

```bash
docker build -t claims-portal:dev src/portal
docker run --rm --name claims-portal --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges \
  -p 127.0.0.1:3000:8080 \
  -e PORTAL_ORIGIN=http://127.0.0.1:3000 claims-portal:dev
```

The default container shows **Access not configured** and denies workflow API
requests. `/healthz` is deliberately public and contains no case or identity data.
This verifies the hosting package, not cloud authentication readiness.

The shipped runtime uses pinned non-root distroless Node 24, without npm, a shell
or build tools. `PORTAL_PACKAGE_MODE=api` selects the backend-only image; the
default combined image retains frontend assets for local/manual use. The static
frontend is published independently in the complete Azure deployment.

If the Docker network cannot complete registry TLS handshakes but host npm works,
populate an ignored host cache over verified HTTPS and mount it read-only at build
time. Lockfile integrity checks still apply; no verification setting is disabled.
The host and image must target the same platform (this recipe uses Linux x64).

```bash
npm ci --prefix src/portal --cache "$PWD/.claims-data/portal-npm-cache" --no-audit --no-fund
docker build --build-context portal-npm-cache=./.claims-data/portal-npm-cache \
  --build-arg NPM_OFFLINE=true -t claims-portal:dev src/portal
```

The cache and npm tooling are absent from the final image. The default online build
remains available where Docker registry access works normally.

For a synthetic Docker preview against host APIs, use
`PORTAL_AUTH_MODE=local`, `PORTAL_LOCAL_CONTAINER=true`, the loopback-published port
above, and `http://host.docker.internal:<port>` backend URLs. On Linux, add
`--add-host host.docker.internal:host-gateway`. Host APIs must themselves support
that connection and retain authentication: ordinary FNOL rejects non-loopback
peers. Prefer running Node on the host for the existing loopback FNOL preview,
or use supported host networking without publishing the portal publicly. Do not
remove a backend guard to make a bridge-network preview work.

## Hosted authentication gate

**Historical deleted API registrations are not reused.** The helper creates new
environment-tagged registrations only after explicit approval. Deploying a Node
container does not resolve MISE compliance. Access defaults to locked until
approved private secret initialization completes.

The optional `oidc` mode implements a browser authorization-code flow with PKCE,
state and nonce through maintained `openid-client`, plus server-side sessions.
It requires all of the following before it starts:

- Explicit `PORTAL_AUTH_APPROVED=true`; this records operator intent, not proof
  of compliance. The security owner must approve the actual runtime and evidence.
- HTTPS `PORTAL_ORIGIN`, tenant-specific Entra issuer, an approved web client and
  its server-side credential. No app, credential, assignment or consent is created.
- A stable random session secret and TLS `PORTAL_REDIS_URL`. Tokens stay in Redis,
  not browser storage or cookies. Use approved private connectivity, ACLs, encryption,
  retention and monitoring for this sensitive store.
- Enabled HTTPS backend URLs and their actual approved delegated API scopes.
  Backend allowed-client configuration/consent must admit the portal client rather
  than assuming the previously approved CLI caller also covers it.
- The real user must have each required backend role. FNOL still validates its
  platform-provided Entra identity; claims still validates its reviewer token.
  Simulator access remains separately authorized.

Reviewer access tokens are forwarded server-to-server only to the API configured
for that scope. Different API scopes can require another interactive authorization;
the client shows a sign-in action rather than manufacturing a shared identity.
Cookies are HttpOnly, SameSite=Lax and HTTPS-only in hosted mode. Mutation routes
require a matching Origin and session CSRF token. Configure exactly one trusted
Azure ingress hop, and do not expose the container port outside that boundary.

The standard OIDC implementation is **not a MISE-compliance claim**. If policy
requires a specific MISE/Microsoft-Web-Auth validator and telemetry, use an approved
authentication boundary or adapt this integration only after that owner confirms
the required runtime/version, App ID coverage and production-instance evidence.
Do not install an arbitrary JWT package or enable anonymous ingress as a workaround.

Managed identity remains appropriate for Azure resources and image pulls; it does
not replace human sign-in or automatically satisfy this API's reviewer contract.

## Validation

```bash
npm --prefix src/portal test
npm --prefix src/portal run build
npm audit --prefix src/portal --omit=dev
```

Browser tests use fresh synthetic backend data and `PORTAL_E2E_URL`:

```bash
cd src/portal
npx playwright install chromium
cd ../..
PORTAL_E2E_URL=http://127.0.0.1:3000 npm --prefix src/portal run test:browser
```

Use a fresh isolated `EMAIL_INTAKE_DATA_DIR` and `CLAIMS_DATA_DIR` for each full
browser run. The ordering test intentionally supersedes the first claims run.
`PORTAL_CHROMIUM_PATH` can select an existing compatible Chromium binary instead
of installing one. Screenshots/traces are ignored local test output.

Verified locally on 2026-11-06: 16 Node routing/HTTP/session checks, all four
real-API browser workflows, desktop/390px mobile screenshots without page-width
overflow, TypeScript/Vite build, and the non-root read-only Docker runtime. The
31 existing FNOL azd/infrastructure contract tests also passed. No Python runtime
or root azd/Bicep authentication/ingress setting changed.

`npm audit --omit=dev` reported zero production dependency vulnerabilities. Trivy
scanned the actual runtime image after npm tooling was removed: zero critical
findings, zero high/critical Node dependency findings, and **48 high-severity OS
package findings with no fixed versions listed** in that database snapshot. These
are unwaived release blockers, not an approved exception. The ignored local report
is `.claims-data/portal-image-scan.json`; counts depend on the vulnerability database.

Cloud ingress, VNet/DNS, actual Entra integration, MISE telemetry, Redis, image
security/cost review and deployment are separate gates, not established by local
tests. The portal image and its eventual release do not block standalone FNOL.