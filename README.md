# FNOL Email Intake and Case Preparation

Framework-free Python prototype for **OD Repair** and **OD Theft** notifications.
Preserve email evidence, read attachments before classification, validate extracted
fields, and let a handler resolve incomplete or conflicting cases.

**See the story first:** open the [offline cinematic demo](demo/index.html), or read
[its short guide](demo/README.md). It illustrates the business journey and objectives,
with relevant Azure services explained at each step, without contacting a live system.

The current implementation is in [src/backend](src/backend/README.md), with a separate
[Streamlit review client](src/review/streamlit_app.py). The original mail-classifier
demo has been [archived under legacy](legacy/README.md); it is not part of the current
runtime or deployment.

## Architecture

```text
Shared mailbox -> Graph delta intake -> Blob originals and manifest -> work queue
                                       |
                                       v
FastAPI on Azure Functions <-> Durable case lifecycle -> Python processing modules
                                       |
                        Cosmos DB cases, sessions and audit
```

Azure OpenAI and Document Intelligence are called directly through SDK/HTTP clients.
Durable runtime history uses its own Storage account, separate from evidence Storage
and Cosmos business records. There is no agent framework, MCP or hosted-agent runtime.

![FNOL prototype architecture](Architecture/email-intake-target-architecture.png)

[Architecture diagram (SVG)](Architecture/email-intake-target-architecture.svg) |
[Infrastructure and deployment prerequisites](infra/README.md)

## Start locally with synthetic data

Use Python 3.13:

```bash
uv venv --python 3.13 src/backend/.venv
uv pip install --python src/backend/.venv/bin/python \
  -r src/backend/requirements-dev.txt -r src/review/requirements.txt
```

Follow the [local quickstart](src/backend/README.md#run-locally-without-azure-or-mailbox-access)
to start the API, local fixture worker and review client in separate terminals.
Try the [synthetic Motor email fixtures](tests/fixtures).

Local mode uses deterministic labeled-text fixtures, SQLite and filesystem evidence.
It is **not** an Azure AI, Cosmos or Durable runtime emulator. The optional actual
local Durable host is documented in the [backend setup](src/backend/README.md#optional-actual-local-durable-host).
Neither local mode nor the Azure backend automatically loads the root private `.env`.

## Test the backend in Azure with azd

The [azd cloud-test guide](infra/README.md#backend-cloud-test-with-azd) reuses the
existing Bicep and deploys only the backend. The review UI stays local. A guarded,
explicit public-test option allows Entra-authenticated API access while all data
services remain private; the Bicep default remains private-only.

Create a dedicated environment and API registration, validate and preview the
resources, then run `azd up` only after accepting the costs. Private endpoints, NAT,
IP and DNS have ongoing charges even when the Function App scales to zero.
Real environment values and outputs stay in ignored local azd state.

## Prototype scope

- One shared mailbox/folder, duplicate-safe intake and body-only replies.
- Original MIME, attachment outcomes and manifests preserved before dispatch.
- Typed classification/fields, source evidence, deterministic completeness/conflict checks.
- Case/session history, handler corrections, explicit retries and versioned handoff bundles.
- Unknown, incomplete and conflicting cases remain visible for review.

Field/document rules are provisional demo rules, not an approved insurance rulebook.
A handler must confirm documentary sufficiency. A ready handoff bundle is **not a
registered claim**. Customer-system registration, RPA and outbound customer email
sending are excluded.

Live mailbox polling is disabled by default. [The Bicep](infra/README.md) defaults to
a new private `rg-fnol-intake-dev` in Sweden Central; azd uses an explicitly configured,
isolated resource group. Entra setup, model quota, private service connectivity and
real-data controls remain deployment prerequisites.

## Repository layout

| Location | Purpose |
|---|---|
| [src/backend](src/backend) | FastAPI/Functions entry point and the active `email_intake` Python package. |
| [src/review](src/review) | Streamlit API client and its dependencies. |
| [tests](tests) | Current prototype tests and synthetic insurance fixtures. |
| [demo](demo/README.md) | Business-focused cinematic of intake, review, handoff and follow-up, with per-step Azure explanations. |
| [infra](infra) | Bicep, development parameters and deployment instructions. |
| [Architecture](Architecture) | FNOL design, diagrams and clearly labeled historical proposals. |
| [legacy](legacy/README.md) | Archived original agents, orchestrator, CLI/demo, dependencies, samples and guides. |

Use the dependency files under [src/backend](src/backend/requirements.txt) and
[src/review](src/review/requirements.txt), not the archived requirements.
Private environment files, existing virtual environments, `.email-intake-data/`,
generated `results/` and imported email metadata are ignored local data, not current
application entry points or files to publish. Legacy samples use explicitly synthetic
parties and identifiers with reserved `.invalid` contact domains.

Before publishing, review `git status --short` and `git diff --cached --stat`.
Env variants, local azd state, Streamlit secrets, local databases, private keys and
`*.local.bicepparam` / `*.local.parameters.json` overrides are ignored. Placeholder-only
env templates, example Functions settings and synthetic fixtures remain publishable.
Ignore rules do not protect files already tracked or deliberately force-added;
never force-add private configuration.

## Validate

```bash
src/backend/.venv/bin/python -m pytest tests -q
src/backend/.venv/bin/pyright --project pyrightconfig.json
node --test demo/story.test.cjs
```

To regenerate the architecture SVG/PNG with isolated drawing dependencies:

```bash
uv run --no-project --python src/backend/.venv/bin/python --with cairosvg --with pillow \
  python Architecture/diagrams/render_email_intake.py
```

Compiled infrastructure contract tests additionally require Azure CLI/Bicep.
See [infrastructure validation](infra/README.md#local-no-deploy-validation) for Bicep
and static-scanner commands.

## License

[MIT](LICENSE)
