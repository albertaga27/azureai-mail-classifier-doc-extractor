# Email intake backend - insurance FNOL prototype

The active FNOL backend. No agent framework, hosted agents, MCP, RPA, claim registration or customer email sending. The original CLI and pipeline are [archived under legacy](../../legacy/README.md) and are not runtime dependencies.

The Python package is `email_intake` (the import-safe spelling of `email-intake`).
Application-specific environment variables use `EMAIL_INTAKE_*`. Update existing
launch settings to this prefix; retired prefixes are not read. Local state defaults
to `.email-intake-data/` and the Cosmos database to `email-intake`. These defaults do
not migrate existing stores; use explicit configuration to reuse an approved store.

Reusable identity, Blob/persistence, evidence grounding, Motor extraction contracts
and OCR code lives in [common](common/README.md). FNOL keeps its own mailbox,
correlation, readiness and Durable policies. Compatibility imports remain in
`email_intake`; claims and the Python review clients consume common directly.
This package is included automatically when publishing the backend directory and
does not add claims agent dependencies to FNOL.

## Agreed scope

- OD Repair and OD Theft, plus Unknown/manual review.
- Provisional, versioned demo-required fields: policy reference, claimant name, vehicle registration, loss date and loss description.
- A handler confirms documentary sufficiency for each evidence revision. This is not an approved insurance document matrix.
- Policy matching stays unverified unless explicitly handler-confirmed.
- One loss per case. Ambiguous replies/multi-loss evidence remain in review.
- New-mail-only Graph intake after an explicit cutover; disabled by default.
- FastAPI, Durable Functions, Cosmos business state and a separate Storage-backed task hub in Azure.
- A [React/Node.js reviewer portal](../portal/README.md), with the original Streamlit
  client retained as an optional local tool. Neither frontend changes backend processing.

## Run locally without Azure or mailbox access

For a business-process preview before running anything, open the
[offline cinematic walkthrough](../../demo/index.html). Its service explanations
describe the proposed Azure architecture; it is not the live application or a setup tutorial.

Use Python 3.13 and run from the repository root:

```bash
uv venv --python 3.13 src/backend/.venv
uv pip install --python src/backend/.venv/bin/python \
  -r src/backend/requirements-dev.txt -r src/review/requirements.txt
```

In **each terminal**, activate the environment and set the same persistent data directory:

```bash
source src/backend/.venv/bin/activate
export PYTHONPATH="$PWD/src/backend"
export EMAIL_INTAKE_MODE=local
export EMAIL_INTAKE_DATA_DIR="$PWD/.email-intake-data"
```

Terminal 1:

```bash
python -m uvicorn email_intake.api:create_app --factory --host 127.0.0.1 --port 8000
```

Terminal 2:

```bash
python -m email_intake.worker
```

Terminal 3:

```bash
streamlit run src/review/streamlit_app.py --server.address 127.0.0.1 \
  --browser.gatherUsageStats false
```

Open the review client on localhost:8501, or OpenAPI on localhost:8000/docs. Upload [the repair fixture](../../tests/fixtures/motor-repair.eml) or [the theft fixture](../../tests/fixtures/motor-theft.eml), explicitly confirming synthetic data. The worker preserves and processes it.

Instead of Terminal 3, start the [Node.js portal](../portal/README.md#local-synthetic-preview).
It calls this same API from its server, without requiring Streamlit or exposing
backend credentials to browser JavaScript. Keep the API and worker terminals running.

The repair's classification/fields come from its **attachment**, not its email body. After processing:

1. Inspect source evidence, missing requirements, candidate fields and session history.
2. Confirm documentary sufficiency with a reason.
3. Refresh after the worker applies the decision; download the new handoff bundle.
4. Upload [the body-only repair reply](../../tests/fixtures/motor-repair-reply.eml). It joins the existing case and deliberately introduces a policy-reference conflict. Previous results remain in session history; the current case requires review again.

**Local mode is explicit test infrastructure:** SQLite, filesystem evidence, a persistent local work queue and deterministic `field_name: value` fixture extraction. It does not secretly fall back when Azure fails, does not claim to run an LLM, and is not a Durable/Cosmos emulator. Only UTF-8 text/HTML attachments are read locally; other formats remain actionable review items. Never use real customer data in this mode.

The standalone worker can also run once with `python -m email_intake.worker --once`. It is not used in Azure.

## Azure runtime

Deployable Function App files live in this directory. `function_app.py` registers:

- The FastAPI ASGI HTTP adapter.
- Folder-delta mailbox polling.
- Pending-receipt/command reconciliation.
- Queue dispatch and poison-work capture.
- A deterministic Durable case lifecycle and evidence/analysis/finalization activities.

The application dependency graph is lazy: serving/importing the API does not instantiate mailbox credentials or run intake. Azure mode calls OpenAI directly using a strict structured-output schema. Document Intelligence starts analysis, persists its operation URL, and is polled from activities separated by Durable timers.

### Important configuration

| Setting | Meaning |
|---|---|
| `EMAIL_INTAKE_MODE` | `local` for fixtures or `azure` for Azure adapters. |
| `EMAIL_INTAKE_DATA_DIR` | Persistent local state/evidence directory; defaults to `.email-intake-data/`. |
| `EMAIL_INTAKE_SYNTHETIC_ONLY` | Defaults to `true`; enables authenticated fixture uploads. |
| `EMAIL_INTAKE_STORAGE_ACCOUNT` | Evidence Blob and work-queue account. |
| `EMAIL_INTAKE_EVIDENCE_CONTAINER` | Defaults to `evidence`. |
| `EMAIL_INTAKE_STORAGE_CONNECTION` | Optional explicit developer/Azurite connection; Azure deployment uses managed identity. |
| `EMAIL_INTAKE_API_URL` | Review client API URL; defaults to `http://127.0.0.1:8000`. |
| `EvidenceStorage__queueServiceUri` | Native queue binding's identity-based evidence endpoint; Bicep also sets its managed-identity credential/client ID. |
| `AzureWebJobsStorage__blobServiceUri`, `__queueServiceUri`, `__tableServiceUri` | **Separate runtime Storage** service endpoints for Functions/Durable; the Bicep uses explicit URIs and the workload identity. |
| `EMAIL_INTAKE_TASK_HUB` | Unique per environment. Never point another deployment at the same hub. |
| `EMAIL_INTAKE_WORK_QUEUE` | Defaults to `case-work`; poison queue is suffixed `-poison`. |
| `COSMOS_ENDPOINT`, `COSMOS_DATABASE` | NoSQL endpoint and database (default `email-intake`); containers `case-data` (`/caseId`) and `intake-index` (`/key`). |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT_NAME` | Direct resource endpoint and deployment; v1 inference. Default deployment name: `gpt-6-luna`. |
| `AZURE_OPENAI_REASONING_EFFORT` | Defaults to `none` for FNOL extraction; `low`, `medium`, `high`, `xhigh`, or empty to omit for an explicitly selected non-reasoning model. |
| `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT` | Layout/OCR endpoint. |
| `AZURE_CLIENT_ID` | Workload user-assigned managed identity client ID. |
| `MICROSOFT_TENANT_ID` | Expected API tenant and optional Graph credential tenant. |
| `MAILBOX_ENABLED` | Defaults to `false`. |
| `OFFICE365_USER_EMAIL`, `OFFICE365_MAILBOX_FOLDER_ID` | The approved mailbox and folder; default folder `inbox`. |
| `MAILBOX_CUTOVER_UTC` | Required explicit timezone-aware cutoff; there is no automatic historical backfill. |
| `EMAIL_INTAKE_SCAN_REQUIRED` | Must be `true` before Graph intake can run. |

For developer access only, AI API keys and an explicit evidence Storage connection can be supplied through environment variables; the Azure Bicep path uses managed identity, not keys. No credentials are loaded automatically from the legacy root `.env`, and no secret belongs in a checked-in file.

The app requires **Entra platform authentication** in Azure, the configured tenant and a `Claims.Reviewer` app role. App Service validates tokens and strips caller-supplied principal headers. A missing platform-auth configuration fails closed; setting a fake principal header is not a supported authentication mode. Local fixture authentication accepts only direct loopback requests and is rejected when hosted in Azure.

See [infrastructure provisioning](../../infra/README.md) for resources, network access, API registration, model quota/version checks and deployment prerequisites. Generating Bicep does not deploy resources or grant Graph mailbox permissions.

The FNOL backend is independently deployable: the root azd service publishes only
this directory, and neither its package nor its runtime requires the claims add-ons.
The default model/version/SKU is `gpt-6-luna` / `2026-09-22` / `DataZoneStandard` in
Sweden Central. The v1 client retains managed-identity authentication and strict
structured JSON, uses `max_completion_tokens` instead of `max_tokens`, and omits
sampling settings. Model changes still need live quota checks and extraction
evaluation; no service or mailbox is enabled by changing a default.

For backend-only cloud testing with a locally run review UI, use the
[azd cloud-test guide](../../infra/README.md#backend-cloud-test-with-azd).
Its public API option is explicit and authenticated; the data services stay private.

### Optional actual local Durable host

Use a current Azure Functions Core Tools version that supports Python 3.13 and Azurite. The old 4.0.5801 host bundled in some environments does not.

Configure `AzureWebJobsStorage` and `EvidenceStorage` for Azurite, plus the names/schedule from [the example settings](local.settings.example.json). To drive the real native queue/Durable triggers with local synthetic business adapters, additionally set:

```text
EMAIL_INTAKE_LOCAL_DURABLE=true
EMAIL_INTAKE_STORAGE_CONNECTION=<full local Azurite connection string>
EMAIL_INTAKE_LOCAL_API_TOKEN=<random local-only bearer token, at least 32 characters>
```

Create `case-work` and `case-work-poison` in Azurite, then run `func start --python` from this directory. Do **not** run the standalone fixture worker at the same time. This mode tests actual Durable checkpoints/timers against Azurite while business records remain SQLite and originals remain filesystem files; it is not Cosmos validation.

Supply that local token in the review client's bearer-token field. The Functions ASGI adapter does not expose the network peer address, so this mode requires an explicit token rather than pretending a missing peer is localhost. The regular loopback Uvicorn fixture server does not require it.

Copy example settings to an ignored `local.settings.json` only when needed. Never commit local settings, SQLite data or raw evidence.

## API and review

- `GET /cases?limit=50&after=...&status=needs_review`
- `GET /cases/{caseId}`
- `GET /cases/{caseId}/messages` and `/messages/{messageKey}/original`
- `GET /cases/{caseId}/documents` and `/documents/{documentId}`
- `GET /cases/{caseId}/sessions`, `/events`, `/audit`
- `GET /cases/{caseId}/handoff`
- `POST /cases/{caseId}/decisions`
- `POST /cases/{caseId}/retry`
- `GET /operations/poison` and `POST /operations/poison/{key}/replay`
- `POST /fixtures/messages` in explicitly synthetic-only mode

Commands require a caller-generated event ID and expected case version. Identical repeated commands are idempotent; changed payloads using the same event ID conflict. Stale versions return 412, busy decisions return 409, and accepted work returns 202 with a case status URL. A retry signals a running lifecycle rather than replacing it; a terminal runtime is restarted in a new, conditionally owned generation.

Documents are returned as downloads, never public/SAS URLs or active HTML. Evidence access is checked against the selected case and scan state.

The Streamlit client takes an API URL and, for Azure, a short-lived Entra bearer token. It never calls storage, AI or Cosmos directly.
Both Python review clients use the shared HTTP helper: HTTPS outside loopback,
no redirects, bounded requests and encoded pagination parameters. Keep
`PYTHONPATH="$PWD/src/backend"` set in the review terminal as shown above.

## Reliability and limits

- Original MIME, normalized email metadata, every attachment outcome and a manifest written last.
- Stable mailbox/message/attachment IDs; same-named attachments cannot overwrite one another.
- Graph pagination/cursors, cutoff checks, expired-cursor recovery and safe replay after partial intake.
- Blob/Cosmos/queue are not one transaction: pending receipts and inbox events are reconciled.
- Conditional Cosmos writes/batches; per-case dispatch ownership and one active session.
- Inbox records, not external events or queue messages alone, define accepted work.
- Bounded activity retries, restartable OCR operation state, explicit technical-failure state and poison-work replay.
- New evidence invalidates old readiness/document confirmation. Handler corrections remain versioned and cannot silently override new conflicting evidence.
- Evidence quotes are checked against actual text and converted to offsets/page references where available.
- Demo confidence threshold: 0.75, explicitly uncalibrated. Field/date checks cannot be overridden by an average confidence score.
- Current pilot bounds: 30 messages/case, 30 attachment documents, 10 MiB/attachment, 30 MiB/synthetic MIME and 100,000 text characters/model input. Exceeded processing limits become review issues, not silent truncation.

Automatic sub-case splitting, ambiguous-case merging, automatic email outreach, production retention policies and the full insurance field/document taxonomy are not implemented. Such cases remain visible for manual handling.

Before any live mailbox is enabled, approve Graph/Exchange mailbox-scoped read access, enable the infrastructure scan option and application scan gate, turn off synthetic-only mode, configure an explicit cutover, verify private network connectivity and use an approved test dataset. Unscanned or malicious originals/documents are not processed or downloadable through the evidence endpoints.

## Validation

```bash
src/backend/.venv/bin/python -m pytest tests -q
src/backend/.venv/bin/pyright --project pyrightconfig.json
```

Tests cover actual attachment-first extraction, body-only replies, deduplication, same-name attachments, pending-publication recovery, cursor replay/expiry, SQLite restart/session reuse, stale decisions, new evidence during processing, evidence grounding, scan gating and authorized evidence access. They also check the email-intake configuration contract and synthetic fixture identifiers/contact domains. Cloud integration still requires provisioned resources and tenant configuration; unit tests are not a claim of live Graph/Cosmos/AI availability.
