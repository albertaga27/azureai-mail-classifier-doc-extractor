(function (root) {
  "use strict";

  const CASE_ID = "case-00000000000000000000000000000101";
  const DOCUMENT_ID = "demo-loss-report";
  const FIELDS = Object.freeze([
    { key: "policy_reference", label: "Policy reference", value: "DEMO-MOTOR-100" },
    { key: "claimant_name", label: "Claimant name", value: "Synthetic Driver" },
    { key: "vehicle_registration", label: "Vehicle registration", value: "DEMO 123" },
    { key: "loss_date", label: "Loss date", value: "2026-01-15" },
    { key: "loss_description", label: "Loss description", value: "Synthetic damage to the front bumper" },
  ]);
  const SOURCE = "case_type: OD Repair\n" + FIELDS.map((field) => `${field.key}: ${field.value}`).join("\n") + "\n";
  const SERVICES = Object.freeze({
    mailbox: { name: "Microsoft 365 + Graph", role: "SHARED MAILBOX", icon: "mail" },
    blob: { name: "Azure Blob Storage", role: "ORIGINAL EVIDENCE", icon: "box" },
    cosmos: { name: "Azure Cosmos DB", role: "CASE MEMORY", icon: "database" },
    queue: { name: "Azure Queue Storage", role: "RELIABLE INTAKE", icon: "workflow" },
    documentIntelligence: { name: "Azure AI Document Intelligence", role: "DOCUMENT READING", icon: "file" },
    openai: { name: "Azure OpenAI", role: "EVIDENCE-BASED EXTRACTION", icon: "spark" },
    functions: { name: "Azure Functions", role: "PROCESSING & RULES", icon: "cloud" },
    durable: { name: "Azure Functions + Durable", role: "CASE COORDINATION", icon: "workflow" },
    entra: { name: "Microsoft Entra ID", role: "AUTHORIZED REVIEW", icon: "shield" },
  });
  const SCENES = Object.freeze([
    {
      label: "First notice", category: "FROM INBOX TO ACTIONABLE CASE", duration: 9,
      title: "Every notification deserves a clear next step.",
      description: "A customer reports a Motor loss to the shared claims mailbox. The objective: turn incoming email into a traceable case, without losing the original context.",
      footnote: "The film follows an illustrative OD Repair notification. No live mailbox is connected.",
      resources: [
        { service: "mailbox", purpose: "Reads notifications and attachments from the approved shared mailbox, including messages without files." },
        { service: "functions", purpose: "Coordinates intake so each new notification enters the same controlled process." },
        { service: "queue", purpose: "Keeps incoming work recoverable when processing is delayed or a technical retry is needed." },
      ],
    },
    {
      label: "Preserve & link", category: "ONE CASE. THE COMPLETE PICTURE.", duration: 9,
      title: "Keep the evidence before interpreting it.",
      description: "Preserve the email, its attachments and their provenance. Open or associate the case, recognize duplicate deliveries, and keep unreadable or missing files visible.",
      footnote: "A missing attachment is a problem to resolve, not a document to silently skip.",
      resources: [
        { service: "blob", purpose: "Preserves original email, attachment content and the evidence inventory before further processing." },
        { service: "cosmos", purpose: "Stores the case identity and links to the messages and documents that belong to it." },
        { service: "queue", purpose: "Hands over references to recorded evidence; repeated delivery does not mean a duplicate case." },
      ],
    },
    {
      label: "Understand", category: "THE EVIDENCE TELLS THE STORY", duration: 12,
      title: "Read it before you classify it.",
      description: "Read the notification and supporting documents together. Identify the case type, propose structured fields and retain the source text behind each value.",
      footnote: "In this example, the attachment supplies the facts. Unknown or uncertain classifications stay reviewable.",
      resources: [
        { service: "documentIntelligence", purpose: "Reads layout and text from PDFs or scans and retains source locations. Plain text, as in this example, can be read directly." },
        { service: "openai", purpose: "Proposes the case type and field values with source references. Missing facts must not be invented." },
        { service: "functions", purpose: "Runs the controlled processing sequence and validates the proposed output against the agreed schema." },
      ],
    },
    {
      label: "Review", category: "COMPLETENESS BEFORE PROGRESSION", duration: null,
      title: "Complete fields are not permission.",
      description: "Check required information, supporting documents and disagreements. The five example fields are present, but a handler must still confirm that the documents are sufficient.",
      footnote: "Missing, uncertain or conflicting information stays actionable. The field and document rules are provisional prototype rules.",
      resources: [
        { service: "functions", purpose: "Applies deterministic completeness and consistency rules; a confidence score cannot override a failed requirement." },
        { service: "cosmos", purpose: "Keeps candidate values, missing requirements and the review reason together with the case." },
        { service: "entra", purpose: "Restricts real review actions to authorized handlers and provides their identity for the audit record." },
      ],
    },
    {
      label: "Recheck", category: "A DECISION BECOMES ACCOUNTABLE PROGRESS", duration: null,
      title: "Recheck the case, not just a score.",
      description: "Record the handler's decision, then reassess the updated case. Information, supporting documents and unresolved conflicts determine the next step.",
      footnote: "Readiness here means preparation for a handler handoff, not policy verification or permission to register a claim.",
      resources: [
        { service: "durable", purpose: "Resumes the same case after handler input and coordinates checkpoints, waits and bounded technical retries." },
        { service: "cosmos", purpose: "Preserves the review decision and creates a new assessment record without replacing the earlier history." },
        { service: "blob", purpose: "Keeps the original evidence available when the updated case is checked again." },
      ],
    },
    {
      label: "Handoff", category: "A VERSIONED SNAPSHOT", duration: 11,
      title: "Ready to hand off. Never rewritten.",
      description: "Prepare a consistent case bundle with the proposed fields, evidence and review outcome. The handler receives a traceable starting point, not another disconnected email.",
      footnote: "A ready handoff is not a registered claim. Policy match remains unverified.",
      resources: [
        { service: "blob", purpose: "Stores the versioned handoff bundle and supporting evidence so an earlier snapshot remains available." },
        { service: "cosmos", purpose: "Records the case outcome, handler confirmation and references to each assessment and bundle." },
        { service: "functions", purpose: "Assembles the agreed handoff format without registering a claim or sending a customer email." },
      ],
    },
    {
      label: "Reply arrives", category: "MORE EVIDENCE. THE SAME CASE.", duration: 10,
      title: "A reply continues the story.",
      description: "Additional information arrives in a body-only reply. Associate it with the original case, preserve it and reassess what has changed.",
      footnote: "Association follows the known reply reference, not a similar subject or policy number.",
      resources: [
        { service: "mailbox", purpose: "Retrieves the follow-up and its known reply references. Messages without attachments are valid evidence too." },
        { service: "blob", purpose: "Preserves the new message alongside the earlier evidence rather than overwriting the original." },
        { service: "durable", purpose: "Signals the existing case to resume with the new information instead of starting a competing case workflow." },
      ],
    },
    {
      label: "Conflict", category: "UNCERTAINTY STAYS VISIBLE", duration: null,
      title: "Changed evidence reopens review.",
      description: "The new policy reference disagrees with the original. Keep both candidates, invalidate old readiness and ask a handler to resolve the conflict.",
      footnote: "No silent overwrite. No silent closure. The earlier ready bundle remains available as a historical snapshot.",
      resources: [
        { service: "cosmos", purpose: "Retains both competing values, their source references and the history of earlier decisions." },
        { service: "functions", purpose: "Flags the disagreement and makes the case actionable for review instead of forcing a best-fit value." },
        { service: "entra", purpose: "Identifies the authorized handler who resolves or corrects the case in the real application." },
      ],
    },
  ]);

  function servicesForScene(index) {
    if (!Number.isInteger(index) || !SCENES[index]) throw new RangeError("Unknown process chapter");
    return SCENES[index].resources.map(({ service, purpose }) => {
      if (!SERVICES[service]) throw new Error(`Unknown service: ${service}`);
      return { id: service, ...SERVICES[service], purpose };
    });
  }

  function initialState() {
    return { scene: 0, approved: false, readinessChecked: false, reviewNote: "", playing: false };
  }

  function gate(state) {
    if (state.scene === 3 && !state.approved) return "review";
    if (state.scene === 4 && !state.readinessChecked) return "readiness";
    return null;
  }

  function navigate(state, target) {
    if (!Number.isInteger(target)) throw new TypeError("A chapter must be an integer");
    let scene = Math.max(0, Math.min(SCENES.length - 1, target));
    if (scene > 3 && !state.approved) scene = 3;
    if (scene > 4 && !state.readinessChecked) scene = 4;
    const result = { ...state, scene };
    if (gate(result) || scene === SCENES.length - 1) result.playing = false;
    return result;
  }

  function approve(state, note, sufficient) {
    if (typeof note !== "string" || !note.trim() || note.length > 2000 || sufficient !== true) {
      throw new Error("Confirm documentary sufficiency and provide a non-blank reason.");
    }
    if (state.scene !== 3) throw new Error("The decision belongs to the human-review chapter.");
    return {
      ...state, approved: true, reviewNote: state.approved ? state.reviewNote : note.trim(),
      scene: 4, playing: false,
    };
  }

  function checkReadiness(state) {
    if (!state.approved || state.scene !== 4) throw new Error("A handler decision is required before rechecking readiness.");
    return { ...state, readinessChecked: true, scene: 5, playing: false };
  }

  function snapshot(state) {
    const stages = [
      { status: "idle", label: "Not started", version: null, evidence: null, session: null },
      { status: "received", label: "Received", version: 2, evidence: 0, session: null },
      { status: "waiting", label: "Waiting for information", version: 4, evidence: 1, session: 1 },
      { status: "waiting", label: "Waiting for information", version: 4, evidence: 1, session: 1 },
      { status: "processing", label: "Readiness check pending", version: 5, evidence: 1, session: 2 },
      { status: "ready", label: "Ready for handoff", version: 7, evidence: 1, session: 2 },
      { status: "received", label: "New information received", version: 8, evidence: 1, session: 2 },
      { status: "review", label: "Needs human review", version: 10, evidence: 2, session: 3 },
    ];
    const history = [];
    if (state.scene >= 2) history.push({ session: "01", label: "Evidence understood", detail: "Document confirmation needed", status: "waiting" });
    if (state.scene >= 4) history.push({
      session: "02", label: state.scene >= 5 ? "Handoff prepared" : "Review recorded",
      detail: state.scene >= 5 ? "Handler confirmation retained" : "Readiness must be rechecked",
      status: state.scene >= 5 ? "ready" : "processing",
    });
    if (state.scene >= 7) history.push({ session: "03", label: "Conflict retained", detail: "Policy references disagree", status: "review" });
    return { ...stages[state.scene], history };
  }

  function handoff(state) {
    if (!state.approved || !state.readinessChecked) throw new Error("The handoff is not ready.");
    const fields = Object.fromEntries(FIELDS.map((field) => {
      const quote = `${field.key}: ${field.value}`;
      const start = SOURCE.indexOf(quote);
      return [field.key, {
        value: field.value,
        candidates: [{ value: field.value, confidence: 1, evidence: [{ document_id: DOCUMENT_ID, quote }] }],
        evidence: [{ document_id: DOCUMENT_ID, quote, start, end: start + quote.length, page: null }],
        confirmed_by: null,
      }];
    }));
    return {
      schema_version: "1.0", rule_version: "motor-demo-1", processor_version: "evidence-first-1",
      case_id: CASE_ID, session_id: "session-00000000000000000000000000000002",
      evidence_version: 1, case_type: "OD Repair",
      classification: {
        lob: "Motor", case_type: "OD Repair", intent: "new_notification", confidence: 1,
        evidence: [{ document_id: DOCUMENT_ID, quote: "case_type: OD Repair" }], multiple_losses: false,
      },
      classification_confirmed_by: null, status: "ready_for_handoff", policy_match: "unverified",
      fields, issues: [],
      documents: [{
        document_id: DOCUMENT_ID, filename: "loss-report.txt", content_type: "text/plain",
        size: new TextEncoder().encode(SOURCE).length, sha256: null,
        blob_path: "raw/demo-mailbox/demo-repair/attachments/demo-loss-report/loss-report.txt", problem: null,
      }],
      source_manifests: ["raw/demo-mailbox/demo-repair/manifest.json"],
      handler_corrections: {}, documents_confirmed_by: "demo-reviewer", policy_confirmed_by: null,
      assigned_to: null, history_url: `/cases/${CASE_ID}/events`,
      generated_at: "2026-01-15T12:04:00+00:00", registered_claim: false,
    };
  }

  const story = Object.freeze({ CASE_ID, DOCUMENT_ID, FIELDS, SOURCE, SERVICES, SCENES, servicesForScene, initialState, gate, navigate, approve, checkReadiness, snapshot, handoff });
  if (typeof module !== "undefined" && module.exports) module.exports = story;
  else root.FnolStory = story;
})(globalThis);
