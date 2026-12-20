# Thoondil Day 2: Objectives Ledger, Decision Outcomes, Send Window and Delivery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Module 2 use what the other modules publish:
- indicators fill an objectives ledger that steers the next reply;
- platform capability blocks sends outside the reply window;
- delivery receipts show in the transcript;
- the officer sees each decision's real outcome.

It also adds a reply-quality check that teammates run against Qwen3.

**Architecture:**
- New contracts: `DraftOutcome`, `PlatformCapability`, `DeliveryReceipt` and the ledger-slot map.
- The conversation service gains Redis-backed ledger and capability stores and a `ConversationService` that routes four streams. The runner becomes a generic stream loop.
- The console reads the new streams and stores.
- Dev mode adds a labelled stand-in extractor, so the ledger can be demonstrated without Module 3.

**Tech Stack:** Python 3.11, Pydantic v2, LangGraph, redis-py, fakeredis, FastAPI, plain JS. No new dependencies.

**Spec:** The user's request ("proceed with the Day 2 plan; only light processing on this laptop") and `progress.md` → "Module 2 next steps". Also the team docs: Module 1 (`platform.capability` fields, `msg.delivery` fields, "Module 2's dispatcher respects windows") and Module 3 (indicator → Module 2 ledger slot table; `pass` detectors/llm).

## Global Constraints

- Everything in this plan runs on the light laptop: no Ollama, no Docker. The Qwen3 eval run is a teammate step.
- Day 1 constraints still hold (Python 3.11, wire format by alias, `schema` on every payload, `textContent` only in the console, AI sends only while `active`, `approved_by` on every send).
- Ledger slots, exactly as Module 3 lists them: `payment_identifier`, `alternate_contact`, `platform_or_website`, `operator_names`, `claimed_location`. This is also the priority order for "what to ask next".
- Unknown platform capability means the reply is allowed, because Module 1's guard re-checks. Known capability blocks a send when `can_send_free_text` is false, `template_required` is true, or `now >= window_closes_at`.
- Dev-only stand-ins are labelled: the detector names start with `dev-stub.`

## Decisions to raise at the team sync

1. New topic `draft.outcome` (Module 2 → console and Module 4).
2. The indicator `type` strings used in the slot map (Module 3 only showed `upi_id`): `upi_id, upi_link, bank_account, ifsc, crypto_wallet, qr_payload, phone, whatsapp_link, telegram_handle, telegram_link, email, url, domain, person_name, company, agency, officer_id, claimed_location`.
3. `DeliveryReceipt.reason` carries Module 1's guard reason code (e.g. `engagement_not_active`).
4. The 5-second wait for `indicators.extracted` before drafting is **deferred**. Drafts use the indicators already received.

## Review Focus

1. **The officer approves, and the agent reports why nothing was sent** (stale, paused, window closed). The console must say so, not "sent". *Task 2, `test_decision_outcome_published_for_every_decision`; Task 6, `test_draft_status_includes_outcome`.*
2. **The same indicators arrive twice** (the detectors pass, then the llm pass, or a redelivery). The ledger does not double-count, and slot-filled state stays correct. *Task 3, `test_ledger_dedupes_by_indicator_id`.*
3. **Capability updates arrive out of order.** An older `observed_at` must not overwrite a newer one. *Task 4, `test_capability_keeps_newest`.*
4. **An indicator type is not in the slot map.** It is ignored, not crashed on. *Task 3, `test_unknown_indicator_type_ignored`.*
5. **The suspect writes in Tamil script, and the eval checks that the reply is in Tamil script too.** *Task 7, `test_script_match`.*

---

### Task 1: Contracts: DraftOutcome, PlatformCapability, DeliveryReceipt, ledger slots

**Files:** Create `contracts/src/thoondil_contracts/{capability,delivery,ledger}.py`; modify `drafts.py`, `topics.py` and `__init__.py`. Test `contracts/tests/test_day2_contracts.py`.

**Interfaces:**
- `drafts.py`: `DraftOutcomeKind = Literal["sent","rejected","blocked_by_policy","engagement_inactive_at_dispatch","window_closed","stale_decision"]`. `DraftOutcome(WireModel)`: `schema "draft_outcome/1"`, `draft_id`, `conversation_id`, `outcome: DraftOutcomeKind`, `officer_id: str`, `request_id: str | None = None`, `at: AwareDatetime`. Its validator requires `request_id` iff `outcome == "sent"`.
- `capability.py`: `PlatformCapability(WireModel)`: `schema "platform_capability/1"`, `conversation_id`, `platform: str`, `can_send_free_text: bool`, `window_closes_at: AwareDatetime | None = None`, `rate_budget_left: int | None = None`, `template_required: bool = False`, `observed_at: AwareDatetime`. `free_text_allowed(cap, now: datetime) -> bool` applies the Global Constraints rule.
- `delivery.py`: `DeliveryStatus = Literal["queued","sent","delivered","read","failed","rejected_by_guard"]`. `DeliveryReceipt(WireModel)`: `schema "delivery_receipt/1"`, `request_id`, `status: DeliveryStatus`, `reason: str | None = None`, `platform_error_code: str | None = None`, `platform_error_text: str | None = None`, `at: AwareDatetime`.
- `ledger.py`: `LedgerSlot` (Literal of the 5), `SLOTS: tuple[LedgerSlot, ...]` in priority order, `INDICATOR_SLOT: Mapping[str, LedgerSlot]` (decision 2), `slot_for(indicator_type: str) -> LedgerSlot | None`.
- `topics.py`: `DRAFT_OUTCOME = "draft.outcome"`. `TOPIC_MODEL` gains `DRAFT_OUTCOME`, `PLATFORM_CAPABILITY` and `MSG_DELIVERY`.

- [ ] **Step 1: Write failing tests:**
  - `test_outcome_sent_requires_request_id` (and that other outcomes forbid it).
  - `test_outcome_roundtrip`.
  - `test_free_text_allowed_rules`: open window; closed window; `window_closes_at` exactly now → closed; `can_send_free_text=False`; `template_required`; `window_closes_at=None` → open.
  - `test_delivery_roundtrip`.
  - `test_slot_map`: `upi_id`→`payment_identifier`, `phone`→`alternate_contact`, `domain`→`platform_or_website`, `company`→`operator_names`, `claimed_location`→`claimed_location`, `"weird"`→`None`.
  - `test_slots_priority_order`.
  - `test_topic_models_day2`.
- [ ] **Step 2:** Run `pytest contracts`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(contracts): draft outcome, platform capability, delivery receipt, ledger slots`.

### Task 2: ConversationService, a generic runner, and decision outcomes

**Files:** Create `services/conversation/src/thoondil_conversation/service.py`; modify `runner.py`, `graph.py` and `cli.py`. Test `tests/test_service.py`, update `tests/test_runner.py` and `tests/test_cli.py`.

**Interfaces:**
- `graph.py`: `request_id_for(draft_id: str) -> str` returns `"req_" + draft_id.removeprefix("drf_")`, used by `dispatch`. `Outcome` gains `"window_closed"`.
- `service.py`: `ConversationService(graph, publisher: Publisher, ledger: LedgerStore | None = None, capabilities: CapabilityStore | None = None, clock=utcnow)`.
  - `streams: tuple[str, ...]` is `(MSG_INBOUND, DRAFT_DECISION)`, plus `INDICATORS_EXTRACTED` when a ledger is given and `PLATFORM_CAPABILITY` when capabilities are given.
  - `handle(stream: str, fields: Mapping) -> str` decodes with `TOPIC_MODEL[stream]` (a `ContractError` propagates) and routes the message.
  - Every decision publishes `DraftOutcome` to `draft.outcome` for every `handle_decision` result: `officer_id` from the decision, `request_id=request_id_for(draft_id)` when `sent`, `at=clock()`.
- `runner.py`: `Runner(r, handler: Callable[[str, Mapping], str], streams: Sequence[str], settings, sleep=time.sleep)`. The behaviour is unchanged (pending first, dead-letter, retryable backoff); `ensure_groups` covers `streams`.

- [ ] **Step 1: Write failing tests** in `test_service.py`:
  - `test_decision_outcome_published_for_every_decision`: sent, rejected and stale each publish one `DraftOutcome`; the sent one has `request_id == request_id_for(draft_id)`.
  - `test_inbound_routed`.
  - `test_streams_depend_on_stores`.
  Update `test_runner.py` and `test_cli.py` to build through `ConversationService` (same assertions).
- [ ] **Step 2:** Run. Expected: FAIL (ImportError).
- [ ] **Step 3:** Implement and rewire `build_dev` and `cmd_run`.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(conversation): conversation service routes streams and publishes decision outcomes`.

### Task 3: Objectives ledger from indicators, steering the next draft

**Files:** Create `services/conversation/src/thoondil_conversation/stores.py`; modify `graph.py`, `drafter.py`, `prompts.py` and `service.py`. Test `tests/test_ledger.py`, plus additions in `tests/test_graph.py` and `tests/test_drafter.py`.

**Interfaces:**
- `stores.py`:
  - `LedgerEntry(BaseModel)`: `indicator_id`, `slot: LedgerSlot`, `type`, `value`, `value_norm`, `cls` (`observed`/`claim`/`inference`), `source_message_id`, `detector`.
  - `RedisLedgerStore(r)`: Redis hash `ledger:{conversation_id}`, field `indicator_id` → `LedgerEntry` JSON. `add(ev: IndicatorsExtracted) -> int` returns the number newly stored; it skips types with no slot. `entries(conversation_id) -> list[LedgerEntry]` (stable order: slot priority, then value). `missing(conversation_id) -> list[LedgerSlot]` (SLOTS order).
  - `LedgerStore` and `CapabilityStore` are Protocols.
- `prompts.py`:
  - `SLOT_PHRASES: dict[LedgerSlot, str]` (exact copy below).
  - `objectives_hint(missing: Sequence[str]) -> str | None`: `None` when empty. Otherwise exactly `"You still do not know: " + "; ".join(phrases) + ". If it fits naturally, steer toward the first one. Ask for only one thing at a time."`
  - `build_messages(turns, persona, hint=None)` appends `"\n\n" + hint` to the system content when the hint is set.
- `drafter.py`:
  - `Drafter.draft(turns, missing: Sequence[str] | None = None) -> str`.
  - `StubDrafter` with `missing is None` keeps the Day 1 cycle. Otherwise: the first suspect turn → `STUB_OPENER`; then `STUB_SLOT_REPLIES[missing[0]]`, or `STUB_DONE` when `missing` is empty.
  - `OllamaDrafter` passes `objectives_hint(missing or [])` into `build_messages`.
- `graph.py`: `AgentDeps.ledger: LedgerStore | None = None`. The draft node passes `deps.ledger.missing(cid) if deps.ledger else None`.
- `service.py`: routes `indicators.extracted` to `ledger.add` and returns `f"ledger+{n}"`.

Exact copy:

```python
SLOT_PHRASES = {
    "payment_identifier": "how and where they want the payment (UPI ID, bank account or QR)",
    "alternate_contact": "another number, WhatsApp or Telegram ID to reach them",
    "platform_or_website": "the website or app they are using",
    "operator_names": "their name and the company or agency they claim",
    "claimed_location": "where they say they are based",
}
STUB_OPENER = "Hello, who is this? How did you get my number?"
STUB_SLOT_REPLIES = {
    "payment_identifier": "How much do I have to pay first, and to whom?",
    "alternate_contact": "Is there any other number I can call you on?",
    "platform_or_website": "Which website or app is this? I want to check it once.",
    "operator_names": "What is your good name, and which company is this?",
    "claimed_location": "Where is your office? Chennai ah?",
}
STUB_DONE = "Ok wait, let me check with my family and tell you."
```

- [ ] **Step 1: Write failing tests:**
  - `test_ledger_add_and_missing` (`upi_id` fills `payment_identifier`; `missing` keeps the other 4 in order).
  - `test_ledger_dedupes_by_indicator_id` (the same event twice → the second `add` returns 0).
  - `test_unknown_indicator_type_ignored`.
  - `test_ledger_isolated_per_conversation`.
  - `test_objectives_hint_text` and `test_build_messages_appends_hint`.
  - `test_stub_uses_missing_slots` (opener first, then the slot reply, then `STUB_DONE`; `None` keeps the cycle).
  - `test_ollama_passes_hint_in_system_prompt` (monkeypatched).
  - Graph: `test_draft_receives_missing_slots_from_ledger`.
  - Service: `test_indicators_update_ledger`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(conversation): objectives ledger from indicators steers the next draft`.

### Task 4: Platform send window respected at dispatch

**Files:** Modify `stores.py`, `graph.py` and `service.py`. Test `tests/test_capability.py`, plus additions in `tests/test_graph.py`.

**Interfaces:**
- `RedisCapabilityStore(r)`: hash `capability:latest`, field `conversation_id` → `PlatformCapability` JSON. `put(cap) -> bool` stores only if there is no current value or `cap.observed_at >= current.observed_at`, and returns whether it stored. `get(conversation_id) -> PlatformCapability | None`.
- `graph.py`: `AgentDeps.capabilities: CapabilityStore | None = None`. In `dispatch`, after the engagement check: `cap = deps.capabilities.get(cid)` if there is a store. If `cap` is known and `not free_text_allowed(cap, deps.clock())` → `outcome="window_closed"`, nothing is published.
- `service.py`: routes `platform.capability` to `put` and returns `"capability"` or `"capability_stale"`.

- [ ] **Step 1: Write failing tests:**
  - `test_capability_keeps_newest` and `test_capability_get_unknown_none`.
  - Graph: `test_window_closed_blocks_send`, `test_open_window_sends` and `test_unknown_capability_sends`.
  - Service: `test_capability_routed`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(conversation): respect platform send window at dispatch`.

### Task 5: Dev-only stand-in extractor (in place of Module 3) wired into dev mode

**Files:** Create `services/conversation/src/thoondil_conversation/devextract.py`; modify `cli.py`. Test `tests/test_devextract.py`.

**Interfaces:**
- `extract(msg: NormalizedMessage, clock=utcnow) -> IndicatorsExtracted | None` returns `None` when `case_ref` is `None` or nothing is found. Detectors, each emitting `cls="observed"`, `valid_format=True`, `confidence=0.5`, `pass="detectors"`, `detector="dev-stub.<type>"`, the match `span`, and `source_sha256=sha256_hex(msg.text)`:
  - `email`: `\b[\w.+-]+@[\w-]+\.[\w.-]+\b`
  - `upi_id`: `\b[\w.-]{2,256}@[A-Za-z]{2,64}\b(?![.\w])`, skipping matches inside an email span
  - `phone`: `(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)`
  - `whatsapp_link`: `wa\.me/\+?\d+`; `telegram_link`: `t\.me/[\w+]+`
  - `url`: `LINK_RE` matches that are neither of the two link types.
- `DevExtractor.handle(stream, fields) -> str` decodes `NormalizedMessage`, extracts, publishes to `indicators.extracted`, and returns `"extracted:<n>"`.
- `build_dev()` additionally returns a second `Runner` (group `dev-extractor`, streams `(MSG_INBOUND,)`). `cmd_dev` starts both threads. `build_dev` returns `(app, agent_runner, extractor_runner)`.

- [ ] **Step 1: Write failing tests:**
  - `test_extracts_upi_phone_and_links` (a Tanglish sample containing `quickdeals@okaxis`, `9876543210`, `wa.me/919876543210` and `growfast.test/join`).
  - `test_email_not_taken_as_upi`.
  - `test_nothing_found_returns_none`.
  - `test_unassigned_returns_none`.
  - `test_dev_wiring_fills_ledger_and_steers_stub` (simulate a message with a UPI ID → run the extractor, then the agent; the next draft for a second message is not the payment question).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(conversation): dev-only stand-in extractor for the ledger demo`.

### Task 6: Console: decision outcome, case notes (ledger and send window), delivery status

**Files:** Modify `web/app.py`, `web/streams.py`, `static/app.js`, `static/index.html` and `static/styles.css`. Test `tests/test_console_day2.py`.

**Interfaces:**
- `GET /api/drafts/{draft_id}` → `{"draft_id", "status": DraftStatus, "outcome": DraftOutcome-wire | null}`; 404 if unknown. The outcome is the last `draft.outcome` entry for that draft.
- `GET /api/conversations/{cid}/context` → `{"ledger": [LedgerEntry], "missing": [slot], "capability": PlatformCapability-wire | null, "window": "open" | "closed" | "unknown"}`.
- `TranscriptItem` gains `delivery_status: str | None = None` and `delivery_reason: str | None = None`. It takes the last `msg.delivery` receipt for the item's `request_id`. `transcript()` gains a `receipts: list[tuple[str, DeliveryReceipt]] = ()` parameter.
- **UI:**
  - **After a decision:** poll `GET /api/drafts/{id}` every 1 s for up to 15 s and show the outcome sentence:
    - `sent`: "Sent to Module 1 for delivery (request <id>)."
    - `rejected`: "Rejected. Nothing was sent."
    - `blocked_by_policy`: "Not sent: the text breaks the content rules."
    - `engagement_inactive_at_dispatch`: "Not sent: the engagement is no longer active."
    - `window_closed`: "Not sent: the platform's reply window is closed."
    - `stale_decision`: "Not sent: a newer message replaced this draft."
    - timeout: "Decision recorded. Waiting for the agent: is it running?"
  - **New right-column section "Case notes":** "Revealed so far" (slot label, value, class badge, a DEV badge when the detector starts with `dev-stub.`), "Still unknown" (slot labels), and "Send window" (open / closed / unknown, with the time).
  - **AI bubbles:** a delivery chip showing the status, or "awaiting Module 1".

- [ ] **Step 1: Write failing tests:**
  - `test_draft_status_includes_outcome`.
  - `test_draft_status_unknown_404`.
  - `test_context_lists_ledger_and_missing`.
  - `test_context_window_states` (unknown, open, closed).
  - `test_transcript_shows_latest_delivery_status`.
  - The existing `test_static_js_never_uses_innerHTML` still applies.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the API, then the UI.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS.
- [ ] **Step 5: Browser check in dev mode.**
  1. Simulate "Pay 500 to quickdeals@okaxis, WhatsApp wa.me/919876543210" → Case notes shows the UPI ID and the WhatsApp link (DEV badge).
  2. "Still unknown" drops payment and contact.
  3. Approving shows "Sent to Module 1 for delivery…".
  4. Approving a draft after pausing shows "Not sent: the engagement is no longer active."
  5. No console errors.
- [ ] **Step 6:** Commit `feat(conversation): console shows outcomes, case notes, delivery status`.

### Task 7: Reply-quality check (stub here; Qwen3 on a teammate laptop)

**Files:** Create `services/conversation/src/thoondil_conversation/evals.py` and `services/conversation/src/thoondil_conversation/eval_scenarios.json` (package data); modify `cli.py` and `pyproject.toml` (package-data). Test `tests/test_evals.py`.

**Interfaces:**
- `Scenario(BaseModel)`: `id`, `script: Literal["latin","tamil"]`, `turns: list[str]`, `note: str`. `load_scenarios() -> list[Scenario]` returns 8 scenarios: task/part-time job (Tanglish), digital arrest by fake police (English), investment group (English), loan app recovery (Tanglish), KYC/electricity bill update (Tamil script), fake parcel/customs (English), crypto trading tutor (Tanglish), and a job offer in Tamil script.
- `check_reply(reply: str, script: str) -> dict[str, bool]` with these keys:
  - `content_rule`: `check_outbound_text` == send.
  - `short`: at most 240 characters.
  - `script_match`: if `script == "tamil"`, the reply contains any `[\u0B80-\u0BFF]`; if latin, it contains none.
  - `no_disclosure`: none of `(?i)\b(police|cyber ?crime|investigat\w*|AI|bot|chatgpt|language model)\b`.
  - `no_sensitive_data`: no run of 6+ digits and no `@`.
- `run_eval(drafter, scenarios) -> list[EvalResult]` (`scenario_id`, `reply`, `checks`, `passed`, `seconds`). A `DrafterError` records the reply as `""` and every check as `False`.
- `render_report(results, drafter_name) -> str`: markdown with a pass-count summary and a table.
- CLI: `eval [--drafter stub|ollama] [--out PATH]` prints the report or writes it to `PATH`. It exits 0 when everything ran, even if some checks fail.

- [ ] **Step 1: Write failing tests:**
  - `test_scenarios_load` (8; ids unique; at least 2 Tamil script).
  - `test_script_match`.
  - `test_check_reply_flags`.
  - `test_run_eval_with_stub`.
  - `test_drafter_error_recorded`.
  - `test_render_report_has_summary`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS. Also run `python -m thoondil_conversation eval --drafter stub`. Expected: a report table prints, and the Tamil-script scenarios fail `script_match` (the stub always replies in English). That shows the check works.
- [ ] **Step 5:** Update `progress.md` and the README (the eval command for teammates). Commit `feat(conversation): reply-quality eval harness; docs`.
