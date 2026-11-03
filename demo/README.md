# FNOL cinematic walkthrough

Open [index.html](index.html) directly in a modern browser. No installation, build,
backend, Azure account or internet connection is needed. All scripts and styles are local.

This is a **business-process and solution-objectives film**, not a developer setup
tutorial. It illustrates the agreed intake-to-handoff scope with an **OD Repair**
example:

1. A loss notification reaches the shared claims mailbox.
2. Original evidence is preserved and linked to a case without duplicate deliveries
   creating duplicate work.
3. The notification and attachment are understood together; proposed fields retain
   their source evidence.
4. Completeness and disagreements are checked; a handler confirms documentary sufficiency
   with a decision reason.
5. The updated case is rechecked against the configured requirements.
6. A traceable, versioned case handoff is prepared.
7. A body-only reply continues the same case.
8. A policy-reference conflict reopens review without overwriting earlier evidence
   or the previous ready bundle.

The **Behind this step** panel changes with every chapter. It names the relevant
Azure/Microsoft 365 services and explains their purpose in plain language: Graph,
Blob and Queue Storage, Cosmos DB, Document Intelligence, Azure OpenAI, Functions,
Durable orchestration and Entra ID. Its expandable note distinguishes the business
case store from Durable's separate runtime Storage and describes the real-data safeguards.

**Solution objectives** summarizes less manual re-entry, traceable facts, accountable
human decisions and continuity across updates. Development commands and the three-process
local setup are deliberately outside the film.

Play/pause, chapter buttons, the chapter slider, arrow keys and the space bar control
the film. Playback pauses at the review and readiness-check gates. Restart clears the demo
state. The motion control and the operating system's reduced-motion preference disable
decorative animations.

**This is a scripted browser visualization, not the live application.** It does not
execute terminal commands, upload data, poll a mailbox, run an LLM or emulate
Durable Functions/Cosmos DB. The downloaded JSON uses illustrative IDs and the real
handoff schema shape; it is not an output from a running backend. A historical
ready bundle remains a historical snapshot after the reply creates a conflict.

Service descriptions explain the **proposed Azure architecture**, not services called
by the film or a claim that the infrastructure has been deployed. Reading plain text
does not require OCR; the document-reading card explicitly distinguishes PDFs/scans.
Policy/customer verification, automatic outreach and claims-system registration are
not automated by this prototype.

See the [solution diagram](../Architecture/email-intake-target-architecture.svg) and
[infrastructure scope](../infra/README.md) for details. The separate
[backend quickstart](../src/backend/README.md) still explains how to run the real
local application; its local extraction is deterministic fixture parsing, not an LLM.

Alternatively, serve the repository root over loopback HTTP so fixture and guide
links work as well:

```bash
python3 -m http.server 8080 --bind 127.0.0.1
```

Then open `http://127.0.0.1:8080/demo/`. This serves static files only; it does not
start the prototype's API or worker.

Pure story-state regression tests use Node's built-in runner, without npm packages:

```bash
node --test demo/story.test.cjs
```
