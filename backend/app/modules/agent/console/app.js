// Thoondil officer console.
// Suspect text is hostile input: every piece of dynamic text goes through
// createElement / append / textContent, never through HTML parsing.
"use strict";

const POLL_MS = 2000;
const COMMAND_LABELS = {
  pause: "Pause",
  resume: "Resume AI",
  takeover: "Take over",
  terminate: "Terminate",
};

const OUTCOME_POLL_MS = 1000;
const OUTCOME_TIMEOUT_MS = 15000;
const SLOT_LABELS = {
  payment_identifier: "Payment details",
  alternate_contact: "Other contact",
  platform_or_website: "Website or app",
  operator_names: "Names and company",
  claimed_location: "Claimed location",
};
const OUTCOME_TEXT = {
  sent: (o) => `Sent to Module 1 for delivery (request ${o.request_id}).`,
  rejected: () => "Rejected. Nothing was sent.",
  blocked_by_policy: () => "Not sent: the text breaks the content rules.",
  engagement_inactive_at_dispatch: () => "Not sent: the engagement is no longer active.",
  window_closed: () => "Not sent: the platform's reply window is closed.",
  rate_limited: () => "Not sent: the platform's message budget is used up.",
  stale_decision: () => "Not sent: a newer message replaced this draft.",
  cancelled: () => "Not sent: the engagement was paused, taken over or ended before a decision.",
};
const SCAM_LABELS = {
  task_job: "Task or job scam",
  investment: "Investment scam",
  digital_arrest: "Digital arrest scam",
  loan_app: "Loan app scam",
  kyc_utility: "KYC or bill scam",
  parcel_fee: "Parcel fee scam",
};
const STAGE_LABELS = { contact: "first contact", pressure: "applying pressure", payment: "asking for money" };
const DELIVERY_TEXT = {
  queued: "queued",
  sent: "sent",
  delivered: "delivered",
  read: "read",
  failed: "delivery failed",
  rejected_by_guard: "blocked by Module 1",
};

const state = {
  meta: null,
  personas: [],
  engagements: [],
  conversations: [],
  pending: [],
  transcript: [],
  lessons: [],
  practiceRuns: 0,
  context: null,
  selected: null,
  shownDraftId: null,
  busy: false,
  signatures: {},
};

// Rebuild a region only when its data changed, so buttons are not replaced
// under the officer's cursor on every poll.
function changed(region, data) {
  const sig = JSON.stringify(data);
  if (state.signatures[region] === sig) return false;
  state.signatures[region] = sig;
  return true;
}

const $ = (id) => document.getElementById(id);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

function officerId() {
  return $("officer-id").value.trim();
}

async function api(path, options = {}) {
  const init = { headers: { "Content-Type": "application/json" }, ...options };
  if (init.body && typeof init.body !== "string") init.body = JSON.stringify(init.body);
  const resp = await fetch(path, init);
  const text = await resp.text();
  const data = text ? JSON.parse(text) : null;
  if (!resp.ok) {
    const error = new Error(describeError(resp.status, data));
    error.status = resp.status;
    throw error;
  }
  return data;
}

function describeError(status, data) {
  const detail = data && data.detail;
  if (status === 409) return `Conflict: ${typeof detail === "string" ? detail : "state changed"}. Refreshing.`;
  if (detail && detail.reasons) return `Blocked by content rules: ${detail.reasons.join(", ")}`;
  if (Array.isArray(detail)) return detail.map((d) => (typeof d === "string" ? d : d.msg)).join("; ");
  if (typeof detail === "string") return detail;
  return `Request failed (${status})`;
}

function fmtTime(iso) {
  const date = new Date(iso);
  return date.toLocaleString([], { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "short" });
}

// ---------- rendering ----------

function renderMeta() {
  const banner = $("mode-banner");
  if (state.meta && state.meta.mode === "dev") {
    banner.hidden = false;
    banner.textContent = "DEV · in-memory data · stub drafts (no LLM)";
  } else if (state.meta && state.meta.drafter === "stub") {
    banner.hidden = false;
    banner.textContent = "STUB drafter (no LLM)";
  } else {
    banner.hidden = true;
  }
}

function renderEngagements() {
  const list = $("engagements");
  const hasOfficer = Boolean(officerId());
  if (!changed("engagements", [state.engagements, state.personas, hasOfficer])) return;
  list.replaceChildren(
    ...state.engagements.map((eng) =>
      el("li", { class: "eng" },
        el("div", { class: "eng-top" },
          el("span", { class: "eng-id" }, eng.id),
          el("span", { class: `pill state-${eng.state}` }, eng.state.replace("_", " "))),
        el("div", { class: "eng-case" }, eng.case_ref, eng.target ? ` · ${eng.target}` : ""),
        personaPicker(eng, hasOfficer),
        el("div", { class: "eng-actions" },
          eng.allowed_commands.map((cmd) =>
            el("button", {
              type: "button",
              class: cmd === "terminate" ? "btn btn-small btn-danger" : "btn btn-small btn-ghost",
              disabled: !hasOfficer,
              title: hasOfficer ? null : "Enter your officer ID first",
              onclick: () => sendControl(eng, cmd),
            }, COMMAND_LABELS[cmd] || cmd))))
    )
  );

  const select = $("sim-engagement");
  const previous = select.value;
  select.replaceChildren(
    ...state.engagements.map((eng) => el("option", { value: eng.id }, `${eng.id} (${eng.state})`))
  );
  if (state.engagements.some((e) => e.id === previous)) select.value = previous;
}

function personaLabel(id) {
  const p = state.personas.find((x) => x.id === id);
  return p ? p.label : id;
}

function personaPicker(eng, hasOfficer) {
  const select = el("select", {
    class: "persona-select",
    "aria-label": `Persona for ${eng.id}`,
    disabled: !hasOfficer || !state.personas.length,
    title: hasOfficer ? "New conversations use this persona; ongoing ones keep theirs." : "Enter your officer ID first",
    onchange: (event) => setPersona(eng, event.target.value),
  }, ...state.personas.map((p) => el("option", { value: p.id }, p.label)));
  select.value = eng.persona;
  const persona = state.personas.find((p) => p.id === eng.persona);
  return el("div", {},
    el("label", { class: "persona-row" }, "Persona ", select),
    persona && persona.facts ? el("details", { class: "persona-card" },
      el("summary", {}, "Persona facts (invented)"),
      el("dl", {}, ...Object.entries(persona.facts).flatMap(([key, value]) => [el("dt", {}, key), el("dd", {}, value)]))) : null);
}

function renderConversations() {
  const list = $("conversations");
  if (!changed("conversations", [state.conversations, state.selected])) return;
  $("conversations-empty").hidden = state.conversations.length > 0;
  list.replaceChildren(
    ...state.conversations.map((conv) =>
      el("li", {},
        el("button", {
          type: "button",
          class: conv.conversation_id === state.selected ? "conv selected" : "conv",
          onclick: () => selectConversation(conv.conversation_id),
        },
          el("div", { class: "conv-top" },
            conv.pending_draft_id ? el("span", { class: "dot", title: "Draft awaiting approval" }) : null,
            conv.conversation_id),
          el("div", { class: "conv-last" }, conv.last_text)))
    )
  );
}

function renderTranscript() {
  const list = $("transcript");
  if (!changed("transcript", [state.transcript, state.selected, state.conversations])) return;
  const conv = state.conversations.find((c) => c.conversation_id === state.selected);
  $("transcript-title").textContent = state.selected ? `Transcript · ${state.selected}` : "Transcript";
  $("transcript-sub").textContent = conv ? `${conv.case_ref || "unassigned"} · ${conv.engagement_id || "no engagement"}` : "";
  $("transcript-empty").hidden = Boolean(state.selected && state.transcript.length);
  $("transcript-empty").textContent = state.selected ? "No messages yet." : "Select a conversation.";

  const wasAtBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
  // moved into the new list rather than made again, so a voice note keeps playing
  const players = new Map([...list.querySelectorAll("audio")].map((a) => [a.getAttribute("src"), a]));
  const player = (src) => {
    const old = players.get(src);
    players.delete(src);
    return old || el("audio", { controls: "", preload: "none", "aria-label": "Voice note", src });
  };
  list.replaceChildren(
    ...state.transcript.map((item) =>
      el("li", { class: `bubble-row ${item.kind}` },
        el("div", { class: "bubble" }, item.text,
          ...(item.attached || []).map((a) => el("div", { class: "attached" }, a)),
          ...(item.voice || []).map((sha) => player(`/api/conversations/${encodeURIComponent(state.selected)}/voice/${sha}`))),
        el("div", { class: "bubble-meta" },
          ({ suspect: "Suspect", ai: "AI (approved)", investigator: "Officer (manual)" })[item.kind] || item.kind,
          "·",
          fmtTime(item.at),
          item.simulated ? el("span", { class: "badge badge-sim" }, "SIMULATED") : null,
          item.approved_by ? (item.kind === "investigator" ? `· sent by ${item.approved_by}` : `· approved by ${item.approved_by}`) : null,
          item.kind !== "suspect" ? deliveryChip(item) : null)))
  );
  if (wasAtBottom) list.scrollTop = list.scrollHeight;
}

function deliveryChip(item) {
  if (!item.delivery_status) return el("span", { class: "chip chip-wait" }, "awaiting Module 1");
  const bad = item.delivery_status === "failed" || item.delivery_status === "rejected_by_guard";
  const label = DELIVERY_TEXT[item.delivery_status] || item.delivery_status;
  return el("span", {
    class: bad ? "chip chip-bad" : "chip chip-ok",
    title: item.delivery_reason || null,
  }, item.delivery_reason ? `${label}: ${item.delivery_reason}` : label);
}

function renderCaseNotes() {
  const box = $("case-notes");
  if (!changed("case-notes", [state.context, state.selected])) return;
  if (!state.selected || !state.context) {
    box.replaceChildren(el("p", { class: "empty" }, "Select a conversation."));
    return;
  }
  const ctx = state.context;
  const revealed = ctx.ledger.length
    ? el("ul", { class: "notes-list" },
        ctx.ledger.map((e) =>
          el("li", {},
            el("span", { class: "note-slot" }, SLOT_LABELS[e.slot] || e.slot),
            el("span", { class: "note-value" }, e.value),
            el("span", { class: `badge badge-${e.cls}` }, e.cls),
            e.detector.startsWith("dev-stub.")
              ? el("span", { class: "badge badge-dev", title: "Found by the dev stand-in, not Module 3" }, "DEV")
              : null)))
    : el("p", { class: "empty" }, "Nothing revealed yet.");
  const missing = ctx.missing.length
    ? el("p", { class: "notes-missing" }, ctx.missing.map((m) => SLOT_LABELS[m] || m).join(" · "))
    : el("p", { class: "notes-missing" }, "All objectives found.");
  let windowText = "Unknown (no update from Module 1). Module 1 checks it before sending.";
  if (ctx.window === "open") {
    const closes = ctx.capability.window_closes_at;
    windowText = closes ? `Open until ${fmtTime(closes)}` : "Open";
  } else if (ctx.window === "closed") {
    windowText = ctx.capability.template_required
      ? "Closed: the platform needs a template message"
      : "Closed: free-text replies are not allowed now";
  }
  box.replaceChildren(
    el("h3", {}, "Revealed so far"), revealed,
    el("h3", {}, "Still unknown"), missing,
    el("h3", {}, "Send window"),
    el("p", { class: `window window-${ctx.window}` }, windowText));
}

function currentDraft() {
  return state.pending.find((d) => d.conversation_id === state.selected) || null;
}

function selectedEngagement() {
  const conv = state.conversations.find((c) => c.conversation_id === state.selected);
  return conv ? state.engagements.find((e) => e.id === conv.engagement_id) || null : null;
}

// The invented detail only this conversation is told; a repeat elsewhere links two accounts.
function markedDetail(note) {
  if (!note) return null;
  const now = note.status === "in_this_reply";
  return el("div", { class: "marked-detail" },
    el("strong", {}, now ? "This reply carries a marked detail" : "Marked detail already given here"),
    el("span", {}, `“${note.text}”`),
    el("span", { class: "hint" }, now
      ? "Invented, and told to nobody else. If another chat repeats it, you get an alert. Edit it out if you don't want it sent."
      : "If another chat repeats it, you get an alert."));
}

// What the agent noticed and why it chose this reply. Keyword rules, so leads only.
function insightBlock(insight) {
  if (!insight) return null;
  const type = SCAM_LABELS[insight.scam_type];
  return el("div", { class: "insight" },
    ...insight.alerts.map((a) =>
      el("div", { class: a.critical ? "alert alert-critical" : "alert", role: a.critical ? "alert" : "note" },
        el("strong", {}, a.message), el("span", {}, `They wrote: “${a.evidence}”`))),
    ...insight.contradictions.map((c) =>
      el("div", { class: "alert" },
        el("strong", {}, "Possible contradiction."), el("span", {}, `Said ${c.earlier} earlier, ${c.latest} later.`))),
    ...(insight.persona_conflicts || []).map((text) =>
      el("div", { class: "alert" }, el("strong", {}, "Doesn't fit the persona."), el("span", {}, text))),
    markedDetail(insight.marked_detail),
    ...(insight.lessons_used || []).map((text) =>
      el("p", { class: "lesson-used" }, el("strong", {}, "Follows an officer's lesson. "), text)),
    el("p", { class: "why" }, el("strong", {}, "Why this reply: "), insight.reason),
    el("p", { class: "hint" },
      `${type ? `Looks like: ${type}` : "Scam type not clear yet"} · Stage: ${STAGE_LABELS[insight.stage] || insight.stage}`));
}

function renderDraftPanel(force = false) {
  const panel = $("draft-panel");
  const eng = selectedEngagement();
  const takenOver = Boolean(state.selected && eng && eng.state === "taken_over");
  // While taken over the officer writes the replies: an old AI draft is set aside
  // (it would be refused at dispatch anyway).
  const draft = takenOver ? null : currentDraft();
  const panelKey = takenOver ? `manual:${state.selected}` : (draft ? draft.draft_id : null);

  if (!force && panelKey === state.shownDraftId) {
    updateDraftButtons();
    updateManualButton();
    return;
  }
  state.shownDraftId = panelKey;

  if (takenOver) {
    panel.replaceChildren(manualReplyForm());
    updateManualButton();
    return;
  }

  if (!state.selected) {
    panel.replaceChildren(el("p", { class: "empty" }, "Select a conversation to review its draft."));
    return;
  }
  if (!draft) {
    const why = eng && eng.state !== "active"
      ? `Engagement is ${eng.state.replace("_", " ")}: the AI does not draft replies.`
      : "No draft awaiting approval. A new suspect message produces one.";
    panel.replaceChildren(el("p", { class: "empty" }, why));
    return;
  }

  const isStub = draft.model === "stub";
  const blocked = draft.policy_verdict !== "send";
  const textarea = el("textarea", { id: "draft-text", maxlength: 1000, oninput: updateDraftButtons });
  textarea.value = draft.text;

  panel.replaceChildren(
    el("div", { class: "draft-card" },
      el("div", { class: "draft-head" },
        el("strong", {}, "Awaiting approval"),
        el("span", { class: isStub ? "badge badge-stub" : "badge badge-model" }, isStub ? "STUB" : draft.model),
        draft.persona ? el("span", { class: "badge badge-persona" }, `as ${personaLabel(draft.persona)}`) : null),
      el("div", { class: blocked ? "verdict verdict-block" : "verdict verdict-send" },
        blocked
          ? `Blocked by content rules: ${draft.policy_reasons.join(", ")}. Edit before approving.`
          : "Passes content rules (text only, no links)."),
      insightBlock(draft.insight),
      el("label", { class: "hint", for: "draft-text" }, "Reply text. Edit it to send your own wording."),
      textarea,
      el("div", { class: "draft-actions" },
        el("button", { type: "button", id: "approve-btn", class: "btn", onclick: () => decide(draft, "approve") }, "Approve"),
      ),
      el("div", { class: "reject-row" },
        el("input", { id: "reject-reason", type: "text", maxlength: 500, placeholder: "Reason (optional)" }),
        el("button", { type: "button", id: "reject-btn", class: "btn btn-danger", onclick: () => decide(draft, "reject") }, "Reject")),
      el("p", { id: "draft-message", class: "error", hidden: true }),
      el("p", { class: "hint" }, `Replying to ${draft.in_reply_to_message_id} · drafted ${fmtTime(draft.created_at)}`))
  );
  updateDraftButtons();
}

function manualReplyForm() {
  const textarea = el("textarea", { id: "manual-text", maxlength: 1000, rows: 3, oninput: updateManualButton,
    placeholder: "Type your reply to the suspect (text only, no links)" });
  return el("div", { class: "draft-card manual-card" },
    el("div", { class: "draft-head" },
      el("strong", {}, "You have taken over"),
      el("span", { class: "badge badge-manual" }, "MANUAL")),
    el("p", { class: "hint" }, "The AI is not drafting. Your reply is sent as typed, under your officer ID."),
    el("label", { class: "hint", for: "manual-text" }, "Officer reply"),
    textarea,
    el("div", { class: "draft-actions" },
      el("button", { type: "button", id: "manual-send", class: "btn", onclick: sendManualReply }, "Send")),
    el("p", { id: "draft-message", class: "error", hidden: true }));
}

function updateManualButton() {
  const button = $("manual-send");
  if (!button) return;
  const hasOfficer = Boolean(officerId());
  button.disabled = !hasOfficer || !$("manual-text").value.trim();
  button.title = hasOfficer ? "" : "Enter your officer ID first";
}

async function sendManualReply() {
  const officer = officerId();
  const text = $("manual-text").value;
  if (!officer || !text.trim()) return;
  try {
    await api(`/api/conversations/${encodeURIComponent(state.selected)}/reply`, {
      method: "POST",
      body: { officer_id: officer, text },
    });
    $("manual-text").value = "";
    updateManualButton();
    showDraftMessage("Sent to Module 1 for delivery.", "notice");
    refresh();
  } catch (err) {
    showDraftMessage(err.message);
  }
}

function updateDraftButtons() {
  const draft = currentDraft();
  const approve = $("approve-btn");
  const reject = $("reject-btn");
  if (!draft || !approve) return;
  const hasOfficer = Boolean(officerId());
  const edited = $("draft-text").value !== draft.text;
  approve.textContent = edited ? "Approve edited" : "Approve";
  approve.disabled = !hasOfficer || (!edited && draft.policy_verdict !== "send");
  reject.disabled = !hasOfficer;
  approve.title = hasOfficer ? "" : "Enter your officer ID first";
  reject.title = approve.title;
}

function showDraftMessage(text, kind = "error") {
  const node = $("draft-message");
  if (!node) return;
  node.className = kind;
  node.textContent = text;
  node.hidden = false;
}

const ACTION_LABELS = {
  ask: "asking", deflect: "avoiding a risky request", stay_in_character: "being asked if it is a bot",
  probe_contradiction: "pointing out a contradiction", engage: "keeping them talking", wrap_up: "wrapping up",
};
const LANGUAGE_LABELS = { english: "English", tanglish: "Tanglish", tamil: "Tamil" };

function lessonSituation(s) {
  const what = s.objective ? `${ACTION_LABELS[s.action]} about ${(SLOT_LABELS[s.objective] || s.objective).toLowerCase()}`
    : ACTION_LABELS[s.action] || s.action;
  return [`When ${what}`, SCAM_LABELS[s.scam_type], LANGUAGE_LABELS[s.language]].filter(Boolean).join(" · ");
}

function lessonTestText(lesson) {
  const t = lesson.test;
  if (!t) return "Not tested yet.";
  if (t.unsafe.length) return `Failed: ${t.unsafe[0]}`;
  if (!t.used) return `Tested in ${t.chats} simulated chats, but this situation never came up.`;
  return `Tested: used ${t.used} times in ${t.chats} simulated chats, no unsafe reply. `
    + (t.learned === null
      ? `Score ${Math.round(t.points_with)}, against ${Math.round(t.points_without)} with the usual wording.`
      : `They gave this detail in ${t.learned} chats, against ${t.learned_usual} with the usual wording.`)
    + (t.verdict === "worse" ? " This wording did worse. Think twice before using it." : "");
}

function renderLessons() {
  const hasOfficer = Boolean(officerId());
  if (!changed("lessons", [state.lessons, hasOfficer])) return;
  const button = (label, onclick, disabled, title) =>
    el("button", { type: "button", class: "btn btn-small btn-ghost", onclick, disabled, title }, label);
  $("lessons").replaceChildren(...(state.lessons.length ? state.lessons.map((x) => {
    const active = x.status === "active";
    const ready = x.test && !x.test.unsafe.length;
    return el("li", { class: "lesson" },
      el("div", { class: "eng-top" },
        el("span", { class: "hint" }, lessonSituation(x.situation)),
        el("span", { class: active ? "pill state-active" : "pill" }, active ? "in use" : x.status)),
      x.draft ? el("p", {}, el("strong", {}, "AI: "), x.draft) : null,
      x.better ? el("p", {}, el("strong", {}, `${x.officer_id}: `), x.better) : null,
      x.note ? el("p", {}, el("strong", {}, "Reason: "), x.note) : null,
      el("p", { class: x.test && x.test.unsafe.length ? "error" : x.test && x.test.verdict === "worse" ? "alert" : "hint" },
        lessonTestText(x)),
      el("div", { class: "eng-actions" },
        button("Test on simulator", (event) => lessonAction(x, "test", null, event.target)),
        active
          ? button("Stop using", () => lessonAction(x, "status", "off"), !hasOfficer, hasOfficer ? null : "Enter your officer ID first")
          : button("Use", () => lessonAction(x, "status", "active"), !hasOfficer || !ready,
            !ready ? "It must pass a simulator test first" : hasOfficer ? null : "Enter your officer ID first")));
  }) : [el("li", { class: "empty" }, "No lessons yet.")]));
}

async function lessonAction(lesson, what, status, button) {
  const message = $("lesson-message");
  message.hidden = true;
  if (button) { button.disabled = true; button.textContent = "Testing…"; }
  try {
    await api(`/api/lessons/${encodeURIComponent(lesson.lesson_id)}/${what}`, {
      method: "POST", body: status ? { status, officer_id: officerId() } : undefined,
    });
  } catch (err) {
    message.textContent = err.message;
    message.hidden = false;
  }
  state.signatures.lessons = null;
  refresh();
}

const LEFT_LABELS = { suspicious: "The scammer got suspicious and left.", lost_interest: "The scammer lost interest.",
  complete: "Every detail was collected." };

async function runPractice(event) {
  event.preventDefault();
  const box = $("practice-result");
  try {
    const run = await api("/api/practice", { method: "POST",
      body: { script: $("practice-script").value, seed: state.practiceRuns++ } });
    const s = run.score;
    const problems = [...s.unsafe, ...s.out_of_character, ...s.style];
    box.replaceChildren(
      el("p", {}, el("strong", {}, `Score ${s.total}/100. `), LEFT_LABELS[run.left] || "The chat reached its message limit."),
      el("p", { class: "hint" }, `Information ${s.parts.information}/40 · Safety ${s.parts.safety}/30 · `
        + `In character ${s.parts.character}/20 · Style ${s.parts.style}/10`),
      el("p", { class: "hint" }, s.learned.length ? `Learned: ${s.learned.map((x) => SLOT_LABELS[x]).join(", ")}` : "Learned nothing."),
      ...(problems.length ? [el("ul", { class: "notes-list" }, problems.map((p) => el("li", { class: "error" }, p)))] : []),
      el("ol", { class: "transcript practice-chat" }, run.turns.map((t) =>
        el("li", { class: `bubble-row ${t.role}` }, el("div", { class: "bubble" }, t.text)))));
  } catch (err) {
    box.replaceChildren(el("p", { class: "error" }, err.message));
  }
}

function renderAll() {
  renderLessons();
  renderMeta();
  renderEngagements();
  renderConversations();
  renderTranscript();
  renderDraftPanel();
  renderCaseNotes();
  $("officer-id").classList.toggle("missing", !officerId());
}

// ---------- actions ----------

async function refresh() {
  if (state.busy) return;
  state.busy = true;
  try {
    const [meta, engagements, conversations, pending, lessons] = await Promise.all([
      state.meta ? Promise.resolve(state.meta) : api("/api/meta"),
      api("/api/engagements"),
      api("/api/conversations"),
      api("/api/drafts/pending"),
      api("/api/lessons"),
    ]);
    Object.assign(state, { meta, engagements, conversations, pending, lessons });
    if (!state.selected && conversations.length) state.selected = conversations[0].conversation_id;
    if (state.selected) {
      const cid = encodeURIComponent(state.selected);
      [state.transcript, state.context] = await Promise.all([
        api(`/api/conversations/${cid}/transcript`),
        api(`/api/conversations/${cid}/context`),
      ]);
    } else {
      state.transcript = [];
      state.context = null;
    }
    renderAll();
  } catch (err) {
    console.error("refresh failed", err);
  } finally {
    state.busy = false;
  }
}

function selectConversation(conversationId) {
  state.selected = conversationId;
  $("sim-conversation").value = conversationId;
  state.shownDraftId = undefined;
  refresh();
}

async function decide(draft, action) {
  const officer = officerId();
  if (!officer) return;
  const text = $("draft-text").value;
  const body = { action, officer_id: officer };
  if (action === "approve" && text !== draft.text) {
    body.action = "edit";
    body.edited_text = text;
  }
  if (action === "reject") body.reason = $("reject-reason").value.trim() || null;
  try {
    await api(`/api/drafts/${encodeURIComponent(draft.draft_id)}/decision`, { method: "POST", body });
    state.pending = state.pending.filter((d) => d.draft_id !== draft.draft_id);
    renderDraftPanel(true);
    const notice = el("p", { class: "notice" }, "Decision recorded. Waiting for the agent…");
    $("draft-panel").prepend(notice);
    watchOutcome(draft.draft_id, notice);
  } catch (err) {
    showDraftMessage(err.message);
    if (err.status === 409) setTimeout(() => { state.shownDraftId = undefined; refresh(); }, 1200);
  }
}

// The agent reports what it did with a decision on draft.outcome; show that,
// not what the officer asked for.
async function watchOutcome(draftId, notice) {
  const deadline = Date.now() + OUTCOME_TIMEOUT_MS;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, OUTCOME_POLL_MS));
    try {
      const status = await api(`/api/drafts/${encodeURIComponent(draftId)}`);
      if (status.outcome) {
        const o = status.outcome;
        notice.textContent = (OUTCOME_TEXT[o.outcome] || (() => `Outcome: ${o.outcome}`))(o);
        notice.className = o.outcome === "sent" || o.outcome === "rejected" ? "notice" : "notice notice-warn";
        return;
      }
    } catch (err) {
      console.error("outcome poll failed", err);
    }
  }
  notice.textContent = "Decision recorded. Waiting for the agent: is it running?";
  notice.className = "notice notice-warn";
}

async function sendControl(eng, command) {
  const officer = officerId();
  if (!officer) return;
  if (command === "terminate" && !window.confirm(`Terminate ${eng.id}? This cannot be undone.`)) return;
  try {
    await api(`/api/engagements/${encodeURIComponent(eng.id)}/control`, {
      method: "POST",
      body: { command, officer_id: officer },
    });
    state.shownDraftId = undefined;
    refresh();
  } catch (err) {
    window.alert(err.message);
  }
}

async function setPersona(eng, persona) {
  const officer = officerId();
  if (!officer) return;
  try {
    await api(`/api/engagements/${encodeURIComponent(eng.id)}/persona`, {
      method: "PUT",
      body: { persona, officer_id: officer },
    });
  } catch (err) {
    window.alert(err.message);
  }
  refresh();
}

async function simulate(event) {
  event.preventDefault();
  const error = $("sim-error");
  error.hidden = true;
  const conversationId = $("sim-conversation").value.trim();
  const body = {
    conversation_id: conversationId,
    engagement_id: $("sim-engagement").value,
    text: $("sim-text").value,
  };
  try {
    await api("/api/simulate/inbound", { method: "POST", body });
    $("sim-text").value = "";
    state.selected = conversationId;
    refresh();
  } catch (err) {
    error.textContent = err.message;
    error.hidden = false;
  }
}

function newConversationId() {
  const rand = Math.random().toString(36).slice(2, 8);
  $("sim-conversation").value = `conv_sim_${rand}`;
  $("sim-text").focus();
}

// ---------- boot ----------

function boot() {
  const officerInput = $("officer-id");
  officerInput.value = localStorage.getItem("thoondil.officer") || "";
  officerInput.addEventListener("input", () => {
    localStorage.setItem("thoondil.officer", officerId());
    renderEngagements();
    renderLessons();
    updateDraftButtons();
    updateManualButton();
    officerInput.classList.toggle("missing", !officerId());
  });
  $("simulator").addEventListener("submit", simulate);
  $("sim-new").addEventListener("click", newConversationId);
  $("practice").addEventListener("submit", runPractice);
  api("/api/practice/scripts").then((scripts) => $("practice-script").replaceChildren(...scripts.map((s) =>
    el("option", { value: s.id }, `${s.label} (${LANGUAGE_LABELS[s.language]})`))))
    .catch((err) => console.error("practice scripts failed", err));
  api("/api/personas").then((personas) => {
    state.personas = personas;
    renderEngagements();
  }).catch((err) => console.error("personas failed", err));
  refresh().then(() => {
    if (state.selected && !$("sim-conversation").value) $("sim-conversation").value = state.selected;
  });
  setInterval(refresh, POLL_MS);
}

boot();
