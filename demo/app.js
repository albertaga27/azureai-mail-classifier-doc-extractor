(function () {
  "use strict";

  const story = globalThis.FnolStory;
  const byId = (id) => document.getElementById(id);
  const sceneContent = byId("scene-content");
  const playButton = byId("play-button");
  const slider = byId("chapter-slider");
  const dialog = byId("overview-dialog");
  const motionQuery = matchMedia("(prefers-reduced-motion: reduce)");
  let state = story.initialState();
  let elapsed = 0;
  let previousTime = null;
  let animationFrame = null;
  let toastTimer = null;
  let reviewDraft = "";
  let sufficientDraft = false;
  let reducedMotion = motionQuery.matches;
  let bundleUrl = null;

  const icon = (name, classes = "") => `<svg class="icon ${classes}" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
  const escape = (text) => String(text).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
  const pad = (number) => String(number).padStart(2, "0");

  function announce(message) {
    byId("announcement").textContent = message;
  }

  function toast(message) {
    clearTimeout(toastTimer);
    byId("toast").textContent = message;
    byId("toast").classList.add("is-visible");
    toastTimer = setTimeout(() => byId("toast").classList.remove("is-visible"), 5000);
  }

  function downloadLink(label, primary = true) {
    if (bundleUrl === null) {
      bundleUrl = URL.createObjectURL(new Blob(
        [JSON.stringify(story.handoff(state), null, 2) + "\n"], { type: "application/json" },
      ));
    }
    return `<a class="${primary ? "primary" : "secondary"}-button" href="${bundleUrl}" download="demo-fnol-repair-handoff-v2.json" data-download>${icon("download")}${label}</a>`;
  }

  function firstNotice() {
    return `<div class="split-scene">
      <article class="mail-card" data-enter>
        <div class="card-top">${icon("mail")}Shared claims mailbox<span class="tag mint">FIRST NOTICE</span></div>
        <div class="mail-body">
          <div class="sender-line"><span class="sender-avatar">SD</span><div><strong>Synthetic Driver</strong><small>driver@synthetic.invalid</small></div></div>
          <h3 class="mail-subject">Synthetic OD Repair notification</h3>
          <p class="mail-text">This is a synthetic training notification. Please read the attached loss report.</p>
          <div class="attachment-chip">${icon("file")}<div><strong>loss-report.txt</strong><small>Supporting loss report attached</small></div></div>
        </div>
      </article>
      <article class="outcome-card" data-enter style="--i:1">
        <span class="small-label">THE BUSINESS OBJECTIVE</span><h3>From another email<br>to a clear next step.</h3>
        <ul class="outcome-list">
          <li>${icon("file")}<span>Capture the request and its evidence.</span></li>
          <li>${icon("spark")}<span>Help the handler understand what is known.</span></li>
          <li>${icon("person")}<span>Keep missing information and decisions visible.</span></li>
        </ul>
        <p>One controlled journey, even when more information arrives later.</p>
      </article>
    </div>`;
  }

  function preserveEvidence() {
    const evidence = [
      ["mail", "Original email", "Sender, date, message and conversation context."],
      ["file", "Supporting attachment", "The loss report is retained as received."],
      ["box", "Evidence inventory", "Every file has a recorded outcome, including problems."],
    ];
    return `<div class="split-scene">
      <div class="storage-stack">
        <span class="small-label">ORIGINALS BEFORE INTERPRETATION</span>
        ${evidence.map(([glyph, label, detail], index) => `<div class="artifact ${index === 2 ? "inventory" : ""}" data-enter style="--i:${index}">${icon(glyph)}<div><strong>${label}</strong><small>${detail}</small></div>${icon("check", "artifact-check")}</div>`).join("")}
        <p class="evidence-caption">Preserve first. Work from the recorded evidence.</p>
      </div>
      <article class="handoff-summary" data-enter style="--i:2">
        <div class="card-top">${icon("file")}Case DEMO-0101<span class="tag mint">LINKED</span></div>
        <dl class="handoff-facts">
          <div><dt>Notification</dt><dd>New Motor loss</dd></div>
          <div><dt>Evidence linked</dt><dd>Email + loss report</dd></div>
          <div><dt>Duplicate delivery</dt><dd>Recognized, not a new case</dd></div>
          <div><dt>File problems</dt><dd>Visible for manual handling</dd></div>
        </dl>
      </article>
    </div>`;
  }

  function extraction() {
    return `<div class="split-scene">
      <article class="document-sheet" data-enter>
        <span class="small-label">SOURCE / loss-report.txt</span><h3>The loss report</h3>
        <p class="document-field"><span>Case type</span><strong>OD Repair</strong></p>
        ${story.FIELDS.map((field) => `<p class="document-field"><span>${field.label}</span><strong>${field.value}</strong></p>`).join("")}
      </article>
      <div data-enter style="--i:2">
        <div class="extraction-top"><h3>Facts with source evidence</h3><span class="tag mint">5 / 5 FOUND</span></div>
        ${story.FIELDS.map((field) => `<div class="field-result"><div><small>${field.label}</small><strong>${field.value}</strong></div>${icon("check")}</div>`).join("")}
        <div class="rule-callout">${icon("clock")}<span>Finding facts is not approving a claim.<br>Supporting documents still need a handler's review.</span></div>
      </div>
    </div>`;
  }

  function review() {
    if (state.approved) return `<div class="review-success" data-enter>${icon("check")}<h3>A human decision is on record.</h3><p>${escape(state.reviewNote)}</p><button class="primary-button" data-action="next">Follow the accepted decision ${icon("arrow")}</button></div>`;
    return `<div class="review-layout">
      <div data-enter>
        <span class="small-label">BEFORE THE CASE CAN MOVE ON</span>
        <ul class="review-checklist">
          <li>${icon("check")}<span>OD Repair identified<small>Supported pilot case type</small></span></li>
          <li>${icon("check")}<span>Five demo fields found<small>Exact source text retained</small></span></li>
          <li>${icon("check")}<span>No field conflicts<small>One loss in this notification</small></span></li>
          <li>${icon("clock")}<span>Documents unconfirmed<small>Human confirmation required</small></span></li>
        </ul>
      </div>
      <form class="review-form" id="review-form" data-enter style="--i:1">
        <h3>${icon("person")}The handler makes the decision</h3>
        <label class="checkbox-label" for="sufficient"><input type="checkbox" id="sufficient" name="sufficient" ${sufficientDraft ? "checked" : ""}><span>I confirm the supporting documents are sufficient for this version of the case.</span></label>
        <label class="input-label" for="review-note">Decision reason <span aria-hidden="true">*</span></label>
        <textarea id="review-note" name="review-note" required maxlength="2000" placeholder="For example: I checked the synthetic loss report and its source fields.">${escape(reviewDraft)}</textarea>
        <button class="primary-button" id="approve-button" type="submit" ${sufficientDraft && reviewDraft.trim() ? "" : "disabled"}>Record review decision ${icon("arrow")}</button>
      </form>
    </div>`;
  }

  function readiness() {
    const checks = [
      ["Supported case type", "OD Repair"],
      ["Required information", "Five example fields present"],
      ["Supporting documents", "Confirmed by the handler"],
      ["Unresolved conflicts", "None in this version"],
    ];
    return `<div class="readiness-board">
      <div class="review-receipt" data-enter>${icon("person")}<div><span class="small-label">HANDLER REVIEW RECORDED</span><p>${escape(state.reviewNote)}</p></div></div>
      <div class="readiness-grid">${checks.map(([label, result], index) => `<div class="readiness-item" data-enter style="--i:${index + 1}">${icon("check")}<div><span>${label}</span><strong>${result}</strong></div></div>`).join("")}</div>
      <div class="readiness-footer" data-enter style="--i:5"><p>Reapply the configured requirements.<br>Policy verification is still a handler responsibility.</p><button class="primary-button" data-action="readiness">${icon("check")}Recheck case readiness</button></div>
    </div>`;
  }

  function handoff() {
    return `<div class="split-scene">
      <article class="bundle-card" data-enter>
        <div class="bundle-icon">${icon("file")}</div><span class="tag mint">REVIEW CYCLE 02 / INFORMATION SET 01</span>
        <h3>A bundle with a memory.</h3>
        <p>Classification, field candidates, source quotes and handler confirmation, frozen into a versioned snapshot.</p>
        ${downloadLink("Download case bundle")}
        <span class="download-format">Illustrative JSON snapshot</span>
      </article>
      <article class="handoff-summary" data-enter style="--i:1">
        <div class="card-top">${icon("file")}Prepared for the handler<span class="tag mint">READY</span></div>
        <dl class="handoff-facts">
          <div><dt>Case type</dt><dd>OD Repair</dd></div>
          <div><dt>Policy reference</dt><dd>DEMO-MOTOR-100</dd></div>
          <div><dt>Sources</dt><dd>Original email + loss report</dd></div>
          <div><dt>Review outcome</dt><dd>Documents confirmed, reason retained</dd></div>
        </dl>
        <p class="policy-boundary">${icon("shield")}A prepared case is not a coverage decision or a registered claim.</p>
      </article>
    </div>`;
  }

  function reply() {
    return `<div class="split-scene">
      <article class="mail-card" data-enter>
        <div class="card-top">${icon("mail")}Follow-up notification<span class="tag amber">BODY ONLY</span></div>
        <div class="reply-reference">Replying to:<br><span>The original Motor loss notification</span></div>
        <div class="mail-body">
          <div class="sender-line"><span class="sender-avatar">SD</span><div><strong>Synthetic Driver</strong><small>Same sender, continuing the conversation.</small></div></div>
          <h3 class="mail-subject">Re: Synthetic OD Repair notification</h3>
          <p class="mail-text">This synthetic follow-up intentionally conflicts with the original policy reference.</p>
          <div class="reply-highlight">Policy reference:<br>DEMO-MOTOR-CHANGED</div>
        </div>
      </article>
      <article class="same-case" data-enter style="--i:2">
        ${icon("reset")}<h3>Continue. Don't duplicate.</h3><p>The known reply is associated with<br>the original case.</p>
        <code>CASE &#183; DEMO-0101</code>
        <div class="same-case-stats"><div><strong>01</strong><span>case retained</span></div><div><strong>02</strong><span>messages linked</span></div><div><strong>00</strong><span>new attachments</span></div></div>
      </article>
    </div>`;
  }

  function conflict() {
    return `<div>
      <div class="conflict-candidates">
        <article class="candidate" data-enter><span class="tag">ORIGINAL ATTACHMENT</span><strong>DEMO-MOTOR-100</strong><p>loss-report.txt<br>Information set 01</p></article>
        <span class="versus" aria-label="conflicts with">&#8800;</span>
        <article class="candidate new" data-enter style="--i:1"><span class="tag coral">NEW EMAIL BODY</span><strong>DEMO-MOTOR-CHANGED</strong><p>Body-only reply<br>Information set 02</p></article>
      </div>
      <div class="conflict-summary" data-enter style="--i:2">${icon("conflict")}<div><strong>Needs review. Both candidates survive.</strong><p>The policy value is unresolved. Supporting documents must be reassessed against the new information. The earlier review and ready bundle remain part of the case history.</p></div></div>
      <div class="scene-actions" data-enter style="--i:3"><button class="primary-button" data-action="restart">${icon("reset")}Replay the story</button>${downloadLink("Earlier handoff v2", false)}<span>The earlier bundle still contains the original policy.</span></div>
    </div>`;
  }

  const scenes = [firstNotice, preserveEvidence, extraction, review, readiness, handoff, reply, conflict];

  function renderResources() {
    byId("resource-step").textContent = `${pad(state.scene + 1)} / ${story.SCENES[state.scene].label}`;
    byId("resource-list").innerHTML = story.servicesForScene(state.scene).map((service) => `
      <article class="resource-card" data-service="${service.id}">
        <div class="resource-icon">${icon(service.icon)}</div>
        <div><span class="small-label">${service.role}</span><h4>${service.name}</h4><p>${service.purpose}</p></div>
      </article>`).join("");
  }

  function renderLedger() {
    const record = story.snapshot(state);
    byId("ledger-case-name").textContent = state.scene >= 2 ? "OD Repair / Motor" : state.scene === 1 ? "Motor loss notification" : "Awaiting first notice";
    byId("ledger-case-id").textContent = state.scene ? "DEMO-0101 / same case throughout" : "No case created yet";
    byId("record-status").dataset.status = record.status;
    byId("ledger-status").textContent = record.label;
    byId("ledger-version").textContent = record.version === null ? "\u2014" : pad(record.version);
    byId("ledger-evidence").textContent = record.evidence === null ? "\u2014" : pad(record.evidence);
    byId("ledger-session").textContent = record.session === null ? "\u2014" : pad(record.session);
    byId("history-count").textContent = pad(record.history.length);
    byId("session-history").innerHTML = record.history.length ? record.history.map((session) => `
      <li class="session-item"><span class="session-index" data-status="${session.status}">${session.session}</span><div><p>${session.label}</p><small>${session.detail}</small></div></li>`).join("") : '<li class="history-empty">Every assessment leaves a record.</li>';
  }

  function updateControls() {
    const gate = story.gate(state);
    const final = state.scene === story.SCENES.length - 1;
    const label = gate === "review" ? "Review required" : gate === "readiness" ? "Recheck required" : final ? "Replay film" : state.playing ? "Pause film" : "Play film";
    playButton.innerHTML = `${icon(gate ? "clock" : final ? "reset" : state.playing ? "pause" : "play")}<span>${label}</span>`;
    playButton.disabled = Boolean(gate);
    playButton.setAttribute("aria-label", label);
    byId("previous-button").disabled = state.scene === 0;
    byId("next-button").disabled = Boolean(gate) || final;
    byId("next-button").title = gate ? "Complete the action in this chapter first" : "Next chapter";
    byId("chapter-count").textContent = `CHAPTER ${pad(state.scene + 1)} / 08`;
    byId("playback-position").textContent = `${pad(state.scene + 1)} \u2014 08`;
    byId("playback-label").textContent = gate === "review" ? "Paused for the handler's decision" : gate === "readiness" ? "Paused to recheck case readiness" : final ? "The story continues with a handler" : state.playing ? "Playing \u00b7 step through at any time" : "Paused \u00b7 explore at your own pace";
    slider.value = String(state.scene);
    slider.setAttribute("aria-valuetext", `Chapter ${state.scene + 1}: ${story.SCENES[state.scene].label}`);
    for (const button of byId("chapter-nav").querySelectorAll("button")) {
      if (Number(button.dataset.scene) === state.scene) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
    }
    document.body.classList.toggle("is-playing", state.playing);
    updateProgress();
  }

  function updateProgress() {
    const duration = story.SCENES[state.scene].duration;
    const fraction = duration ? Math.min(elapsed / duration, .98) : 0;
    const progress = Math.min(100, (state.scene + fraction) / 7 * 100);
    slider.style.setProperty("--progress", `${progress}%`);
  }

  function stopFrame() {
    if (animationFrame !== null) cancelAnimationFrame(animationFrame);
    animationFrame = null;
    previousTime = null;
  }

  function tick(timestamp) {
    if (!state.playing) return;
    if (previousTime !== null) elapsed += Math.min((timestamp - previousTime) / 1000, .2);
    previousTime = timestamp;
    const duration = story.SCENES[state.scene].duration;
    if (duration && elapsed >= duration) {
      goTo(state.scene + 1, false);
      return;
    }
    updateProgress();
    animationFrame = requestAnimationFrame(tick);
  }

  function syncFrame() {
    stopFrame();
    if (state.playing) animationFrame = requestAnimationFrame(tick);
  }

  function render(focus = false) {
    const scene = story.SCENES[state.scene];
    byId("scene-number").textContent = pad(state.scene + 1);
    byId("scene-category").textContent = scene.category;
    byId("scene-title").textContent = scene.title;
    byId("scene-description").textContent = scene.description;
    byId("scene-footnote").textContent = scene.footnote;
    sceneContent.innerHTML = `<div class="scene-enter">${scenes[state.scene]()}</div>`;
    renderLedger();
    renderResources();
    updateControls();
    syncFrame();
    if (focus) byId("scene-title").focus({ preventScroll: true });
    announce(`Chapter ${state.scene + 1}. ${scene.title}${story.gate(state) ? " Complete the action before continuing." : ""}`);
  }

  function goTo(target, manual = true) {
    const next = story.navigate({ ...state, playing: manual ? false : state.playing }, target);
    if (target > next.scene) toast(next.scene === 3 ? "First, confirm the supporting documents and record a reason." : "Recheck the reviewed case before preparing the handoff.");
    if (next.scene !== state.scene) elapsed = 0;
    state = next;
    render(manual);
  }

  function togglePlayback() {
    if (story.gate(state)) return;
    if (state.scene === story.SCENES.length - 1) {
      restart(true);
      return;
    }
    state = { ...state, playing: !state.playing };
    updateControls();
    syncFrame();
  }

  function restart(play = false) {
    clearTimeout(toastTimer);
    byId("toast").classList.remove("is-visible");
    byId("toast").textContent = "";
    if (bundleUrl !== null) URL.revokeObjectURL(bundleUrl);
    bundleUrl = null;
    state = { ...story.initialState(), playing: play };
    elapsed = 0;
    reviewDraft = "";
    sufficientDraft = false;
    render();
  }

  function setMotion(value) {
    reducedMotion = value;
    document.body.classList.toggle("reduce-motion", value);
    byId("motion-button").setAttribute("aria-pressed", String(value));
    byId("motion-button").textContent = value ? "Motion reduced" : "Reduce motion";
  }

  byId("chapter-nav").innerHTML = story.SCENES.map((scene, index) => `<button class="chapter-button" data-scene="${index}" aria-label="Chapter ${index + 1}: ${scene.label}"><span>${pad(index + 1)}</span><strong>${scene.label}</strong></button>`).join("");
  byId("chapter-nav").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-scene]");
    if (button) goTo(Number(button.dataset.scene));
  });
  playButton.addEventListener("click", togglePlayback);
  byId("previous-button").addEventListener("click", () => goTo(state.scene - 1));
  byId("next-button").addEventListener("click", () => goTo(state.scene + 1));
  byId("restart-button").addEventListener("click", () => restart());
  slider.addEventListener("input", () => goTo(Number(slider.value)));

  sceneContent.addEventListener("input", () => {
    const note = byId("review-note");
    const sufficient = byId("sufficient");
    if (!note || !sufficient) return;
    reviewDraft = note.value;
    sufficientDraft = sufficient.checked;
    byId("approve-button").disabled = !sufficientDraft || !reviewDraft.trim();
  });
  sceneContent.addEventListener("submit", (event) => {
    if (event.target.id !== "review-form") return;
    event.preventDefault();
    state = story.approve(state, byId("review-note").value, byId("sufficient").checked);
    elapsed = 0;
    render(true);
    toast("Review recorded in the illustration. Recheck the case before preparing its handoff.");
  });
  sceneContent.addEventListener("click", (event) => {
    if (event.target.closest("a[data-download]")) {
      toast("Demo handoff v2 download requested. Illustrative IDs and data only; no live case was changed.");
      return;
    }
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    if (button.dataset.action === "readiness") {
      state = story.checkReadiness(state);
      elapsed = 0;
      render(true);
    } else if (button.dataset.action === "restart") restart();
    else if (button.dataset.action === "next") goTo(state.scene + 1);
  });

  byId("overview-button").addEventListener("click", () => {
    state = { ...state, playing: false };
    updateControls();
    syncFrame();
    dialog.showModal();
  });
  byId("close-overview").addEventListener("click", () => dialog.close());
  dialog.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      dialog.close();
    }
  });
  dialog.addEventListener("click", (event) => {
    if (event.target !== dialog) return;
    const rectangle = dialog.getBoundingClientRect();
    if (event.clientX < rectangle.left || event.clientX > rectangle.right || event.clientY < rectangle.top || event.clientY > rectangle.bottom) dialog.close();
  });
  byId("motion-button").addEventListener("click", () => setMotion(!reducedMotion));
  motionQuery.addEventListener("change", (event) => setMotion(event.matches));

  document.addEventListener("keydown", (event) => {
    if (dialog.open || event.target.closest("input, textarea, select, button, a, summary, [contenteditable]")) return;
    if (event.key === "ArrowRight") {
      event.preventDefault();
      goTo(state.scene + 1);
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      goTo(state.scene - 1);
    } else if (event.key === " ") {
      event.preventDefault();
      togglePlayback();
    }
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && state.playing) {
      state = { ...state, playing: false };
      updateControls();
      syncFrame();
    }
  });

  setMotion(reducedMotion);
  render();
})();
