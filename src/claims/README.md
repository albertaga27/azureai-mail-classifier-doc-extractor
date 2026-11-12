# Claim-update assessment

An advisory continuation alongside the existing email/FNOL workflow. Synthetic
Guidewire/Databricks-style events reference documents already present in Blob.
The engine produces versioned next-best-action (NBA) bundles. It never writes to
Guidewire, sends customer messages, executes recommendations, transfers Doxis
documents, or calls an AI gateway.

## Runtime boundaries

```text
Simulator Function App -> Claims intake Function App -> Service Bus claim-updates
                                                        |
Existing evidence Blob -> Container Apps engine / LangGraph + DeepAgents
                                                        |
                             Run state + checkpoints -> JSON / Markdown bundles
                                                        |
                                  Node review portal -> reviewed bundle revision
```

The two Function Apps use the same allowlisted package, configured with different
`CLAIMS_FUNCTION_ROLE` values and independent identities, settings and host storage.
The engine uses a different container entry point. Root `azd up` now deploys all
these services independently alongside FNOL and the static review portal. See
[the full procedure](../../infra/README.md#complete-solution-with-azd).

Reusable identity, Blob/persistence adapters, OCR, evidence grounding and Motor
extraction contracts come from [common](../backend/common/README.md). Claims does
not import or package `email_intake`. Its Functions ZIP and container include only
the claims package plus common; FNOL mailbox/case/queue and Durable code is absent.
The new state container is `claim-runs`, partitioned by `/caseId`, where `caseId`
is the canonical claim ID. The name is retained for compatibility with the shared
transaction adapter, not for email correlation.

## Run locally

Use Python 3.13 and run from the repository root. Do not install agent dependencies
into the FNOL environment or load the private root environment file.

```bash
uv venv --python 3.13 src/claims/.venv
uv pip install --python src/claims/.venv/bin/python -r src/claims/requirements-dev.txt
source src/claims/.venv/bin/activate
export PYTHONPATH="$PWD/src/claims:$PWD/src/backend"
export CLAIMS_MODE=local
export CLAIMS_MODEL_MODE=fixture
export CLAIMS_DATA_DIR="$PWD/.claims-data"
export CLAIMS_EVIDENCE_DIR="$PWD/tests/fixtures/claim-evidence"
export CLAIMS_SYNTHETIC_ONLY=true
export CLAIMS_SIMULATOR_ENABLED=true
export CLAIMS_WORKER_ENABLED=true
python -m uvicorn claim_assessment.api:create_app --factory \
  --host 127.0.0.1 --port 8001 --no-proxy-headers
```

In a second terminal:

The [containerized Node.js portal](../portal/README.md#local-synthetic-preview) is
the combined FNOL/claims reviewer. Configure its claims and simulator API URLs
to this loopback API; no Streamlit process is needed. The original client remains
available as an alternative with these commands:

```bash
source src/claims/.venv/bin/activate
export PYTHONPATH="$PWD/src/claims:$PWD/src/backend"
export CLAIMS_API_URL=http://127.0.0.1:8001
python -m streamlit run src/claims/review_app.py \
  --server.address 127.0.0.1 --server.port 8502 \
  --server.headless true --server.enableCORS true --browser.gatherUsageStats false
```

Open http://127.0.0.1:8502 or the API at http://127.0.0.1:8001/docs.
The local `all` API combines roles for a synthetic, loopback-only preview. That is
not the cloud deployment topology. Proxy headers are intentionally not trusted.

Emit `initial`, refresh when processing finishes, and download the draft JSON and
Markdown summary. Review every action with a reason to publish a new bundle
revision. Emit `updated` to add the follow-up report and withdraw the fixture's
obsolete repair-estimate request. Existing bundles remain accessible, but their
live run view becomes `is_current=false` and further review is rejected.

Available scenarios: `initial`, `duplicate`, `updated`, `out_of_order`,
`missing_document`, and `revision_conflict`. Emit `updated` before `out_of_order`
to demonstrate ordering protection. Use `revision_conflict` after `initial` to
demonstrate same-version payload rejection. The synthetic simulator maintains a
read-only claim-snapshot view. It has no endpoint for applying recommended actions.

**Local fixture mode does not call an LLM or simulate Cosmos/Service Bus.** It
uses the real LangGraph runtime with a persistent SQLite checkpointer, filesystem
evidence/artifacts and a separately persisted SQLite acceptance ledger. Its field
analysis deliberately reuses deterministic labeled-text fixture extraction. Only
synthetic text evidence is processed locally; PDF/image OCR needs a configured
Document Intelligence endpoint and authenticated access.

For optional direct-model testing, set `CLAIMS_MODEL_MODE=azure`,
`CLAIMS_OPENAI_ENDPOINT` and `CLAIMS_OPENAI_DEPLOYMENT`, then authenticate locally
through an approved `DefaultAzureCredential` source. The deployment defaults to
`gpt-6-luna`, matching the independently deployable FNOL default; validate model/version,
quota and structured-output support before using Azure. The default v1 client omits
sampling controls and uses `max_completion_tokens` with reasoning effort `low`.
The model deployment's SKU, not the client, determines EU/global processing. There is no model
fallback to fixtures after an Azure failure. No subscription was queried or billed
as part of these offline tests.

Use a fresh isolated `CLAIMS_DATA_DIR` when changing model/pipeline configuration.
A completed business run is not silently recomputed, and a partial checkpoint
rejects configuration changes with `execution_configuration_changed` rather than
mixing model results. Revert to the original configuration to recover that run.

## Inputs and outputs

`POST /claim-updates` accepts a strict `claim.updated` envelope. Its source event
ID, correlation ID, timezone-aware occurrence time, explicit synthetic flag,
canonical claim snapshot, positive claim/evidence revisions and document references
are required. The request body is capped at 512 KiB. Each reference has a document
ID, content type, relative claim-prefixed Blob name, SHA-256 and optional Blob
version ID. URLs, SAS tokens, traversal and cross-claim paths are rejected.

Claim revisions are monotonically increasing integers in this prototype. If a
real upstream source uses opaque ETags, an adapter must supply an authoritative
ordering/mapping contract; timestamps must not be substituted silently. Ordering
uses `(claim revision, evidence revision)`. Event IDs are scoped to source + claim.
Equivalent deliveries share one business run; a reused version with changed
content is a conflict. The preserved first event records the original run context.

Each bundle includes:

- Claim/event/run IDs, correlation ID and exact source revisions/references.
- Cited extracted field candidates, including conflicting values when present.
- Classification, fraud-indicator, recovery and weather assessment outcomes.
- Stable action IDs, priorities, rationale, citations and human-approval flags.
- Missing/unreadable/oversized evidence and unavailable external-service limits.
- Processor/prompt/rule/model identifiers and draft/review revision metadata.
- `advisory_only=true` and `write_back_performed=false`.

Fraud output is evidence-based inconsistency review, not a calibrated score or
fraud determination. Recovery output does not establish liability. No historical
weather provider is configured, so weather is explicitly unavailable. Citation
validation checks source membership and exact unique quotes/offsets; it does not
prove the semantic truth of an LLM's interpretation. A qualified handler remains
responsible for reviewing the output.

The Azure model path uses bounded DeepAgents specialists and a composer within an
explicit LangGraph workflow. No file/action tools are sent to the model, returned
tool calls are rejected, and automatic LangSmith tracing is disabled. Outer graph
nodes are checkpointed synchronously. A failure during an individual model call
can repeat that call on retry; this is not exactly-once model execution.

## API

- `GET /health` returns non-sensitive runtime flags.
- `POST /claim-updates` accepts work durably and returns 202.
- `GET /runs?limit=50&after=...` lists assessment runs with a cursor.
- `GET /claims/{claimId}/runs/{runId}` includes current/superseded state.
- `GET /claims/{claimId}/runs/{runId}/bundle` and `/summary` download output.
- `GET /claims/{claimId}/runs/{runId}/documents/{documentId}` downloads verified evidence.
- `POST /claims/{claimId}/runs/{runId}/reviews` publishes a reviewed revision.
- `POST /claims/{claimId}/runs/{runId}/retry` requires an event ID and reason.
- `GET /simulator/scenarios`, `GET /simulator/claims/{claimId}`, and
  `POST /simulator/events` are simulator-only endpoints.

Reviews require the expected bundle revision and a decision/reason for every
current action ID. Approve/edit/reject never executes an action. Review and retry
event IDs are idempotent and reject changed payloads. A newer accepted claim
revision immediately makes older runs ineligible for further approval. Historical
reviewed bundles retain their original decisions and basis; use the live run view
to determine whether they are current.

## Recovery and evidence controls

Accepted events, run records and the claim head are committed in one claim
partition transaction. A publication-pending ledger bridges database and Service
Bus; the intake timer republishes after failure. Session messages carry references
only (`SessionId=claimId`, `MessageId=runId`). The engine persists notification
receipt before completing the message, then processes accepted work independently
of broker locks. A conditional per-claim lease with renewal prevents concurrent
owners; source-version checks still apply independently of FIFO delivery.

One run corresponds to one claim/evidence revision, without batching updates into
FNOL sessions. Pending older revisions can be marked superseded instead of paying
for obsolete model work. An already-running obsolete assessment may finish into
historical storage, but cannot become the latest assessment or be reviewed.

Evidence integrity is verified before use. Azure scan verdicts are checked before
document bytes are downloaded. Missing references become explicit limitations;
changed hashes fail closed. Use Blob versioning or immutable source paths to
retain historical reproducibility. Generated artifacts use separate storage and
immutable paths. They are never public or returned as SAS URLs.

OCR reuses the existing persisted operation-URL/polling adapter. Polling is bounded
and checkpointed. Technical failures require an explicit retry. The prototype
does not implement production retention/backup, DLQ operations UI, evaluation
datasets, per-adjuster claim assignment, or production workload sizing.

## Azure configuration and deployment boundary

**Cloud infrastructure and packaging are included; live integration still requires
the deployment validation gates.** Claims uses separate Bicep modules and azd
services without merging its package or state with FNOL. Provisioning requires
an approved resource/cost/network plan and environment-scoped identities.

Provisioned resources: two independently configured Function Apps and host
Storage accounts; the engine Container App; a session-enabled `claim-updates`
Service Bus queue with dead-lettering; preloaded evidence and separate artifact
containers; a `claims-assessment` Cosmos database; `claim-runs` (`/caseId`) and
`graph-checkpoints` (`/partition_key`) containers; direct model/OCR endpoints;
managed identities; private connectivity; approved API app registrations/roles;
and operational telemetry. A no-ingress job preloads only the hash-verified synthetic
catalog using immutable writes. Account-scoped malware scanning supplies real scan
tags; no clean verdict is fabricated. Do not reuse FNOL task hubs or work queues.

The maintained `langchain-azure-cosmosdb` `CosmosDBSaverSync` supplies the Azure
checkpoint contract; `langgraph-checkpoint-sqlite` supplies the local saver.
Database/containers must pre-exist. The engine verifies the checkpoint container
before initializing the SDK. No custom Cosmos checkpoint implementation is used.
Live Cosmos checkpointer behavior still requires cloud integration testing.
The installed saver constructs its own `DefaultAzureCredential`; it cannot yet
receive the shared factory's explicit managed-identity credential through a public
parameter. Keep `CLAIMS_CLIENT_ID` and `AZURE_CLIENT_ID` aligned and verify that
checkpoint authentication uses the intended identity before cloud deployment.

| Setting | Purpose |
|---|---|
| `CLAIMS_MODE` | `local` or `azure`; hosted Azure rejects local storage mode. |
| `CLAIMS_MODEL_MODE` | `fixture` or `azure`; Azure storage mode requires Azure models. |
| `CLAIMS_FUNCTION_ROLE` | `intake` or `simulator` when publishing the Functions package. |
| `CLAIMS_WORKER_ENABLED` | `true` for the engine container; false for the Function Apps. |
| `CLAIMS_SIMULATOR_ENABLED` | Explicit opt-in; simulator also requires synthetic-only mode. |
| `CLAIMS_SYNTHETIC_ONLY` | Defaults true. Keep true for this prototype. |
| `CLAIMS_TENANT_ID`, `CLAIMS_API_AUDIENCE` | Expected v2 Entra issuer/tenant and token audience for each API. |
| `CLAIMS_CLIENT_ID` | Workload user-assigned managed identity client ID. |
| `CLAIMS_STORAGE_ACCOUNT` | Storage account holding separate evidence/artifact containers. |
| `CLAIMS_EVIDENCE_CONTAINER`, `CLAIMS_ARTIFACT_CONTAINER` | Defaults `claim-evidence` / `claim-artifacts`. |
| `CLAIMS_COSMOS_ENDPOINT`, `CLAIMS_COSMOS_DATABASE` | Separate claim state database; default `claims-assessment`. |
| `CLAIMS_CHECKPOINT_CONTAINER` | Dedicated `/partition_key` container; default `graph-checkpoints`. |
| `CLAIMS_SERVICEBUS_NAMESPACE`, `CLAIMS_QUEUE_NAME` | Namespace FQDN and session queue name. |
| `CLAIMS_OPENAI_ENDPOINT`, `CLAIMS_OPENAI_DEPLOYMENT` | Direct Azure OpenAI endpoint/deployment. |
| `CLAIMS_OPENAI_API_VERSION` | Defaults `v1`; an explicit dated version uses the legacy Azure client instead. |
| `CLAIMS_OPENAI_REASONING_EFFORT` | Defaults `low`; use a supported reasoning level, or empty to omit for a non-reasoning model. |
| `CLAIMS_DOCUMENT_ENDPOINT` | Direct Document Intelligence layout/OCR endpoint. |
| `CLAIMS_INTAKE_URL`, `CLAIMS_INTAKE_AUDIENCE` | Simulator-to-intake HTTPS URL and application token scope base. |

Azure APIs verify JWT signature, issuer, tenant, audience, expiry and app role:
`Claims.Ingest`, `Claims.Simulator`, or `Claims.Reviewer`, according to endpoint.
Caller-supplied platform-principal headers are not accepted as authentication.
The current reviewer role grants access to the prototype's entire claim dataset;
fine-grained claim assignment is a production prerequisite.

Set identity-based `AzureWebJobsStorage` endpoints and credential/client ID for
each Function App, as in the existing FNOL infrastructure. Source evidence needs
read/tag access; artifact storage needs write access; the intake identity needs
Service Bus sender access; the engine needs receiver access and Cosmos data access.
The simulator identity needs only approved source/catalog access, its synthetic
snapshot store and the intake app role. Scope permissions to the selected resources.

For a real local Functions host, use current Core Tools + Azurite. Set
`CLAIMS_REQUIRE_LOCAL_TOKEN=true` and a random local-only token of at least 32
characters in ignored settings; do not commit it. The ASGI Functions adapter has
no reliable loopback peer address, so tokenless local requests fail closed. The
example settings intentionally leave the token blank. Azure uses Entra, not this
local token. Configure the role explicitly per separately hosted app.

Build an allowlisted Functions ZIP from the repository root:

```bash
PYTHONPATH=src/claims:src/backend src/claims/.venv/bin/python -m claim_assessment.package
```

The ZIP includes the new Functions entry point and the shared Python package, but
not the FNOL Function entry point, fixtures, private settings, credentials or data.
Deploy the same package independently for intake and simulator only after approval.

The engine image uses the repository root as its build context:

```bash
docker build -f src/claims/Dockerfile -t claims-advisory:dev .
```

The deployed runtime is a pinned non-root distroless C/C++ base with current
CPython 3.13, production packages and only required shared libraries. SQLite is
built from the checksum-pinned upstream release in [runtime-sources.json](runtime-sources.json),
not the older distro library. Compilers, package managers, shell utilities and
interactive-only Python extensions stay out of the final image. Package inventory
is retained for copied system libraries. `node scripts/azd-cloud.mjs images` also
prepares and verifies the SQLite source cache when container HTTPS is unavailable.

It validates installed dependencies during the build, removes pip and its bundled
dependencies from the runtime, and runs as UID 10001. Current OS security updates
are installed during construction. Rebuild and scan the resulting image, review
remaining findings and pin an approved digest before deploying. A passing build
or functional test is not image-security approval.

### Offline wheelhouse build

An optional named context supports an offline Python installation without copying
wheels into image layers or weakening TLS verification. Use it when the container
network cannot reach PyPI but the approved host HTTPS path works. Keep the normal
build above for environments with working container package access.

Run from the repository root, using a Python 3.13 Linux environment compatible
with the image's target architecture:

```bash
mkdir -p .claims-data/wheelhouse
curl --fail --silent --show-error --location \
  --output .claims-data/pip.pyz https://bootstrap.pypa.io/pip/pip.pyz
src/claims/.venv/bin/python .claims-data/pip.pyz download \
  --only-binary=:all: --dest .claims-data/wheelhouse \
  -r src/claims/requirements.txt
docker build --build-context claims-wheels=./.claims-data/wheelhouse \
  --build-arg PIP_NO_INDEX=true \
  -f src/claims/Dockerfile -t claims-advisory:dev .
```

The wheelhouse is read-only during installation and absent from the final image.
`PIP_NO_INDEX` is a build argument, not a persisted runtime setting. This disables
Python index access during the build; base-image pulls and OS security updates
still require network access. Freeze and approve the resolved artifacts for a
production release rather than treating a local wheel download as a release lock.

### Docker integration tests

Build `claims-advisory:dev` first, then opt in explicitly:

```bash
CLAIMS_DOCKER_TESTS=true src/claims/.venv/bin/python -m pytest \
  tests/test_claim_containers.py -q
```

`CLAIMS_DOCKER_IMAGE` can select a different prebuilt image. Tests never deploy to
Azure or invoke a live model. They use fresh labeled Docker volumes, read-only
synthetic evidence, non-root containers, a read-only root filesystem, dropped
capabilities, and loopback-only published ports. A generated local test token is
passed through the process environment, not committed or printed. Tests clean up
only their own containers and data volumes; the built image remains available.

The six checks cover runtime contents, native SDK discovery of intake/simulator
Function roles, HTTP role/auth/request-size boundaries, grounded bundle export,
review idempotency, stale-review rejection, an update accepted while the engine is
stopped, unchanged bundle bytes after restart, concurrent duplicate delivery, and
evidence-integrity failures. Intake and engine run as separate API processes with
a shared local SQLite ledger. This is not a real Service Bus/Cosmos deployment or
an Azure Functions host test.

### Verified image results (2026-11-06)

- The offline image build and dependency validation passed; runtime pip is absent.
- All six real-Docker integration checks passed after pip removal.
- Thirty application/model-path tests passed inside the image with networking
  disabled. The packaging-only test was excluded because the runtime intentionally
  omits build inputs; it remains covered by the host suite. Temporary test tools
  were mounted/installed in ephemeral test storage, not added to the image.
- The preceding host suite passed 31 claims tests and a clean claims typecheck.
- Trivy scanned an exported image archive without access to the Docker socket;
  Docker Scout required sign-in and was not used as verification proof.
- The high/critical rescan reports zero Python findings and zero critical findings.
  It still reports 49 OS package findings across 13 distinct high-severity advisories,
  with no fixed version listed by that scanner/database snapshot. These are an
  outstanding production security gate, not suppressed or waived findings.

The tested local image digest is
`sha256:5dd00dcc6a2227d03c05503c15362712f84b424bcee3ac13aa3f1f726e658e7f`.
The generated scan report is kept in ignored `.claims-data/claims-image-scan.json`.
Counts can change with the vulnerability database or base image. Rebuild/retest
and reassess OS fixes or formally approved compensating controls before deployment.

## Validation

```bash
src/claims/.venv/bin/python -m pytest tests/test_claim_assessment.py -q
src/claims/.venv/bin/python -m pyright --project src/claims/pyrightconfig.json
src/backend/.venv/bin/python -m pytest tests -q
src/backend/.venv/bin/python -m pyright --project pyrightconfig.json
```

The original environment intentionally skips the claims tests if LangGraph is not
installed; the separate claims command is a required verification gate. Tests use
real SQLite graph persistence and offline model/JWT probes, not live model, Blob,
Cosmos, Service Bus or Functions-host integration. Preserve these distinctions in
demo claims and deployment readiness reports.