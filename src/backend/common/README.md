# Shared backend components

FNOL, claim assessment and the Python review clients consume this package. It lives
inside the existing backend deployment root so the FNOL Functions app can still
publish `src/backend` without sibling-directory imports or a new build step.
The claims ZIP and container explicitly include `common`, not `email_intake`.

## Ownership

| Module | Shared responsibility |
|---|---|
| `azure` | Azure host detection, managed/developer credential selection and cognitive token scope. |
| `blobs` | Blob protocol, filesystem/Azure adapters and immutable JSON artifacts. |
| `store` | SQLite/Cosmos conditional records, ETags and partition-local transactions. |
| `exceptions` | Persistence conflicts, missing records and rejected commands. |
| `documents` | Evidence/citation schemas, exact unique quote grounding and normalization. |
| `motor` | Explicitly shared Motor extraction contracts and deterministic synthetic fixtures. |
| `ocr` | Document Intelligence HTTP transport, persisted operations, result caching and expiry recovery. |
| `review_client` | Bounded, non-redirecting API requests for both Streamlit review clients. |

Dependency direction is `email_intake / claim_assessment / review -> common -> SDKs`.
Common must not import either workflow, Streamlit or the claims agent framework.
FNOL compatibility imports remain available from its original evidence, store,
model, provider and grounding modules. New consumers should import common directly.

Keep FNOL correlation, mailbox/queue handling, readiness rules and Durable behavior
in `email_intake`. Keep claim events, specialist prompts, graph state, recommendations,
Service Bus and review publication in `claim_assessment`. Shared transport does not
mean shared resource configuration, databases, containers, queues or API permissions.
The Node portal remains an HTTP client and does not import Python modules.

## Reliability and security

- Functions and Container Apps hosts use an explicit `ManagedIdentityCredential`;
  local Azure development retains `DefaultAzureCredential`. Explicit developer AI
  keys and the separately configured Graph application credential remain supported.
- Resource factories reuse their clients, unwind initialized resources on failure,
  and expose `close()`. Standalone FastAPI lifespans own and close one instance.
- Both persistence adapters require an explicit transaction container, enforce the
  100-operation limit, and preserve ETag conditions. FNOL and claims wrappers supply
  different container names. Cosmos SDK retry behavior is not replaced.
- OCR persists operation references and immutable results. Polling remains owned
  and bounded by Durable timers or the claims graph; the shared helper never sleeps.
  Only expired 404/410 operations are resubmitted. Other HTTP failures propagate.
- Review clients send credentials only to their configured API. HTTPS is required
  except for loopback development, redirects are refused, writes are not retried,
  and list cursors are passed as encoded query parameters.
- FNOL platform authentication and claims JWT validation deliberately remain
  separate. The refactor does not approve MISE, tenant permissions or cloud access.

## Remaining production checks

The installed `CosmosDBSaverSync` creates its own `DefaultAzureCredential` and has
no public token-credential injection parameter. Claims still checks the selected
managed identity against `AZURE_CLIENT_ID` and rejects `COSMOSDB_KEY`. Pinning the
checkpoint credential requires an upstream supported adapter change; the shared
factory cannot enforce it. Validate checkpoint identity and least-privilege data
access in Azure before deployment.

Cross-partition listing cost, continuation-token pagination, production telemetry,
retention/backup, real model extraction quality and live identity/network/scan
integration remain deployment work. Synthetic tests and mocked SDK contracts do
not verify those properties. This refactor does not provision resources, broaden
permissions or change the FNOL-only root deployment topology.

## Validation

Run the applications in their separate Python environments:

```bash
src/backend/.venv/bin/python -m pytest tests -q
src/backend/.venv/bin/pyright --project pyrightconfig.json
src/claims/.venv/bin/python -m pytest tests/test_common.py tests/test_claim_assessment.py -q
src/claims/.venv/bin/pyright --project src/claims/pyrightconfig.json
```

The shared tests enforce dependency direction, immutable evidence, atomic rollback,
container selection, ETag controls, OCR state transitions and review URL handling.
The claims packaging test imports the generated ZIP in isolated Python without the
FNOL package. Optional Docker integration tests validate the separately built image.