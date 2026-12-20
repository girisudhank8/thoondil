# Thoondil Day 3: Officer Take-over Replies, Shared History, Message Budget Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
- Make "Take over" useful. While an engagement is `taken_over`, the officer types and sends replies from the console.
- When the AI resumes, it knows what the officer said.
- The agent also holds replies when the platform's message budget is used up.

**Architecture:**
- **Console:** a new endpoint publishes an `OutboundRequest` with `origin="human_manual"`.
- **Agent:** it reads `msg.outbound.request`, keeps the officer's turns in a Redis store, and merges them into the thread history at the next suspect message.
- **Dispatch:** a check for `rate_budget_left == 0`.

**Tech Stack:** As Day 2. No new dependencies.

**Spec:** The user's request ("proceed with building the next light part; only light processing on this laptop") and `progress.md` → "Module 2 next steps" (light items). The heavy items stay with teammates: Qwen3 prompt tuning and building the Docker image.

## Global Constraints

- Day 1 and Day 2 constraints still hold. Nothing here needs Ollama or Docker.
- Manual replies are allowed only while the engagement is `taken_over`. They pass the same content rule (text only, no links, at most 1000 characters). They carry `approved_by` = the officer and `origin="human_manual"`.
- The agent never treats its own `ai_approved` requests as officer turns.

## Review Focus

1. **A manual reply for a conversation the console has never seen, or one under a different engagement.** Expected: rejected (404 / 409), nothing published. *Task 1, `test_manual_reply_unknown_conversation_404`, `test_manual_reply_requires_taken_over`.*
2. **The same officer request is redelivered.** Expected: the history holds it once. *Task 2, `test_manual_turn_store_dedupes`.*
3. **The officer replies while an old AI draft is still pending.** Expected: the officer's reply goes out, and the old draft is still blocked at dispatch because the engagement is not active. *Covered by the Day 1 dispatch re-check; Task 1 `test_manual_reply_publishes_request`.*
4. **Budget 0 but the window is open.** Expected: `rate_limited`, nothing sent; an unknown budget (`None`) sends. *Task 3.*

---

### Task 1: Officer manual reply while taken over

**Files:** Modify `services/conversation/src/thoondil_conversation/web/app.py`, `web/streams.py`, `static/app.js` and `static/styles.css`. Test `tests/test_manual_reply.py`.

**Interfaces:**
- `POST /api/conversations/{cid}/reply`, body `{"officer_id": OfficerId, "text": str (1..1000)}` → 202 `{"request_id": ...}`.
  - 404 if no suspect message is known for `cid`.
  - 409 `"engagement is <state>; take over first"` unless the conversation's engagement is `taken_over`.
  - 422 `{"reasons": [...]}` on a content-rule block.
  - Otherwise it publishes `OutboundRequest(request_id=new_id("req"), origin="human_manual", approved_by=officer, decision_trace_id=None, policy_verdict="send", not_before=clock())`. `case_ref` and `engagement_id` come from the conversation's latest suspect message.
- `TranscriptItem.kind` gains `"investigator"` (outbound requests with `origin == "human_manual"`).
- **UI:**
  - When the selected conversation's engagement is `taken_over`, the draft panel shows "You have taken over. The AI is not drafting." plus an "Officer reply" textarea and a Send button (disabled without an officer ID).
  - The transcript labels officer messages "Officer (manual)", in a distinct colour.

- [ ] **Step 1: Write failing tests:**
  - `test_manual_reply_publishes_request`
  - `test_manual_reply_requires_taken_over`
  - `test_manual_reply_unknown_conversation_404`
  - `test_manual_reply_blocks_links`
  - `test_manual_reply_needs_officer`
  - `test_transcript_marks_investigator_messages`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the API, then the UI.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS. `node --check app.js` passes.
- [ ] **Step 5:** Commit `feat(console): officer replies while taken over`.

### Task 2: The agent learns the officer's turns

**Files:** Modify `stores.py`, `graph.py`, `service.py` and `cli.py`. Test `tests/test_manual_turns.py`.

**Interfaces:**
- `stores.py`:
  - `RedisManualTurnStore(r)`: hash `manual:{conversation_id}`, field `request_id` → JSON `{"text", "message_id", "at"}`.
  - `add(req: OutboundRequest) -> bool` uses HSETNX and returns whether the turn is new.
  - `turns(conversation_id) -> list[Turn]` (role `investigator`, sorted by `at`).
  - `ManualTurnStore` Protocol.
- `AgentDeps.manual: ManualTurnStore | None = None`. The ingest node returns `turns = manual.turns(cid) + [suspect turn]`; `merge_turns` dedupes by `message_id`.
- `ConversationService(..., manual=None)`: when given, `streams` gains `MSG_OUTBOUND_REQUEST` (before inbound). `handle` returns `"manual_turn"`, `"manual_turn_dup"` or `"ignored_own"` (for `origin != "human_manual"`).
- `build_dev` and `cmd_run` wire it.

- [ ] **Step 1: Write failing tests:**
  - `test_manual_turn_store_dedupes`
  - `test_manual_turns_sorted`
  - `test_service_ignores_own_ai_requests`
  - `test_next_draft_sees_officer_turns` (FakeDrafter records an `investigator` turn before the new suspect turn)
  - `test_dev_takeover_then_resume_keeps_history` (dev wiring: takeover → manual reply → resume → simulate → the drafter's turns include the officer's text)
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(conversation): agent keeps officer take-over turns in its history`.

### Task 3: Message budget at dispatch

**Files:** Modify `contracts/.../drafts.py`, `graph.py`, `static/app.js`. Tests in `contracts/tests/test_day2_contracts.py`, `tests/test_capability.py`.

**Interfaces:**
- `DraftOutcomeKind` and `Outcome` gain `"rate_limited"`.
- Dispatch, after the window check: known capability with `rate_budget_left == 0` → `rate_limited`, nothing published. `None` or `> 0` sends.
- Console text: `"Not sent: the platform's message budget is used up."`

- [ ] **Step 1: Write failing tests:**
  - `test_rate_budget_zero_blocks_send`
  - `test_rate_budget_unknown_or_positive_sends`
  - `test_outcome_rate_limited_valid`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest`. Expected: all PASS.
- [ ] **Step 5:** Browser check (dev mode): take over `eng_demo` → send an officer reply → the transcript shows "Officer (manual)". Resume → simulate → a STUB draft appears. No console errors.
- [ ] **Step 6:** Update `progress.md` and the README. Commit `feat(conversation): hold replies when the message budget is used up; docs`.
