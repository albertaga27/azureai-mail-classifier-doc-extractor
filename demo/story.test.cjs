const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const story = require("./story.js");

function readyState() {
  const review = story.navigate(story.initialState(), 3);
  return story.checkReadiness(story.approve(review, "Checked the synthetic report and its source fields.", true));
}

test("the film cannot skip human confirmation or a readiness recheck", () => {
  const blocked = story.navigate(story.initialState(), 7);
  assert.equal(blocked.scene, 3);
  assert.equal(story.gate(blocked), "review");
  assert.equal(blocked.playing, false);
  const accepted = story.approve(blocked, "Reviewed synthetic evidence.", true);
  assert.equal(story.navigate(accepted, 7).scene, 4);
  assert.equal(story.gate(accepted), "readiness");
  assert.equal(story.checkReadiness(accepted).scene, 5);
});

test("confirmation needs both an explicit checkbox and a meaningful reason", () => {
  const state = story.navigate(story.initialState(), 3);
  for (const note of ["", "   ", "a".repeat(2001)]) {
    assert.throws(() => story.approve(state, note, true));
  }
  assert.throws(() => story.approve(state, "Reviewed", false));
  assert.throws(() => story.checkReadiness(state));
  assert.throws(() => story.handoff(state));
});

test("the exact attachment values and source offsets are carried into the handoff", () => {
  const bundle = story.handoff(readyState());
  assert.equal(bundle.case_type, "OD Repair");
  assert.equal(bundle.schema_version, "1.0");
  assert.equal(bundle.rule_version, "motor-demo-1");
  assert.equal(bundle.status, "ready_for_handoff");
  assert.equal(bundle.policy_match, "unverified");
  assert.equal(bundle.registered_claim, false);
  assert.equal(bundle.documents_confirmed_by, "demo-reviewer");
  for (const field of story.FIELDS) {
    const value = bundle.fields[field.key];
    assert.equal(value.value, field.value);
    assert.equal(value.evidence[0].document_id, story.DOCUMENT_ID);
    const citation = value.evidence[0];
    assert.equal(story.SOURCE.slice(citation.start, citation.end), citation.quote);
    assert.ok(citation.quote.includes(field.value));
    assert.equal(citation.page, null);
  }
});

test("a reply keeps the case identity and reopens review without mutating the ready snapshot", () => {
  const ready = readyState();
  const earlier = JSON.stringify(story.handoff(ready));
  const conflict = story.navigate(ready, 7);
  const snapshot = story.snapshot(conflict);
  assert.equal(snapshot.status, "review");
  assert.equal(snapshot.evidence, 2);
  assert.equal(snapshot.session, 3);
  assert.deepEqual(snapshot.history.map((session) => session.session), ["01", "02", "03"]);
  assert.equal(story.handoff(conflict).case_id, story.handoff(ready).case_id);
  assert.equal(JSON.stringify(story.handoff(conflict)), earlier);
  assert.equal(story.handoff(conflict).fields.policy_reference.value, "DEMO-MOTOR-100");
});

test("playback stops at gates and the final scene, and restart creates a clean story", () => {
  const playing = { ...story.initialState(), playing: true };
  assert.equal(story.navigate(playing, 1).playing, true);
  assert.equal(story.navigate(playing, 3).playing, false);
  assert.equal(story.navigate({ ...readyState(), playing: true }, 7).playing, false);
  const restarted = story.initialState();
  assert.equal(restarted.scene, 0);
  assert.equal(restarted.approved, false);
  assert.equal(story.snapshot(restarted).history.length, 0);
});

test("returned bundles are independent and an accepted reason is not overwritten on replay", () => {
  const ready = readyState();
  const first = story.handoff(ready);
  first.fields.policy_reference.value = "MUTATED";
  assert.equal(story.handoff(ready).fields.policy_reference.value, "DEMO-MOTOR-100");
  const revisited = story.navigate(ready, 3);
  assert.equal(story.approve(revisited, "A different later note", true).reviewNote, ready.reviewNote);
});

test("navigation rejects invalid chapters and clamps valid chapter boundaries", () => {
  assert.throws(() => story.navigate(story.initialState(), Number.NaN));
  assert.throws(() => story.navigate(story.initialState(), "2"));
  assert.equal(story.navigate(story.initialState(), -100).scene, 0);
  assert.equal(story.navigate(readyState(), 100).scene, 7);
});

test("the film's evidence and reply agree with the actual repository fixtures", () => {
  const repair = readFileSync(join(__dirname, "../tests/fixtures/motor-repair.eml"), "utf8");
  const reply = readFileSync(join(__dirname, "../tests/fixtures/motor-repair-reply.eml"), "utf8");
  assert.ok(repair.includes("Please read the attached loss report."));
  for (const line of story.SOURCE.trim().split("\n")) assert.ok(repair.includes(line), line);
  assert.ok(reply.includes("In-Reply-To: <motor-repair-001@synthetic.invalid>"));
  assert.ok(reply.includes("policy_reference: DEMO-MOTOR-CHANGED"));
  assert.ok(!reply.includes("Content-Disposition: attachment"));
});

test("the narrative and main view describe business work, not developer setup", () => {
  const html = readFileSync(join(__dirname, "index.html"), "utf8");
  const narrative = story.SCENES.map(({ title, description, footnote }) => `${title} ${description} ${footnote}`).join("\n");
  assert.doesNotMatch(narrative, /terminal|uvicorn|localhost|sqlite|202 Accepted|worker|refresh/i);
  assert.doesNotMatch(html, /<pre\b|uvicorn|EMAIL_INTAKE_MODE|setup-dialog|Three local processes/i);
  assert.equal(story.SCENES[0].label, "First notice");
  assert.match(html, /Solution objectives/);
  assert.match(html, /Behind this step/);
});

test("the architecture links resolve to the email-intake diagrams", () => {
  const html = readFileSync(join(__dirname, "index.html"), "utf8");
  assert.match(html, /href="\.\.\/Architecture\/email-intake-target-architecture\.png"/);
  assert.match(html, /href="\.\.\/Architecture\/email-intake-target-architecture\.svg"/);
  const svg = readFileSync(join(__dirname, "../Architecture/email-intake-target-architecture.svg"), "utf8");
  assert.match(svg, /<title>Email Intake: Insurance FNOL Case Preparation<\/title>/);
  const png = readFileSync(join(__dirname, "../Architecture/email-intake-target-architecture.png"));
  assert.equal(png.subarray(1, 4).toString(), "PNG");
});

test("every chapter explains the relevant services and mappings change with the process", () => {
  const used = new Set();
  for (let index = 0; index < story.SCENES.length; index++) {
    const services = story.servicesForScene(index);
    assert.equal(services.length, 3);
    assert.equal(new Set(services.map((service) => service.id)).size, services.length);
    for (const service of services) {
      used.add(service.id);
      assert.ok(service.name && service.icon && service.role);
      assert.ok(service.purpose.length >= 40, service.id);
    }
  }
  assert.deepEqual([...used].sort(), Object.keys(story.SERVICES).sort());
  assert.deepEqual(story.servicesForScene(2).map((service) => service.id), ["documentIntelligence", "openai", "functions"]);
  assert.ok(story.servicesForScene(6).some((service) => service.id === "durable"));
  assert.throws(() => story.servicesForScene(-1), RangeError);
  assert.throws(() => story.servicesForScene(8), RangeError);
});

test("the service explanation keeps workflow storage and business state distinct", () => {
  const html = readFileSync(join(__dirname, "index.html"), "utf8");
  assert.match(html, /Cosmos DB stores business cases/);
  assert.match(html, /runtime history uses a separate Azure Storage account, not Cosmos DB/);
  assert.match(html, /must be enabled and verified before real mailbox intake/);
  assert.match(html, /No cloud deployment is represented by this film/);
  assert.match(html, /claim registration and customer-system actions are not automated here/);
});
