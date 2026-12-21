# Day 4: Personas and case.control — Implementation Plan

> **For agentic workers:** executed inline (superpowers:executing-plans), test-first. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Module 2's backend gets two missing pieces. (1) Victim personas: an officer picks one per engagement, and each conversation keeps the persona it started with. (2) The agent reacts to `case.control`: it cancels pending drafts when an engagement is paused, taken over or terminated, and drafts a fresh reply on resume.

**Architecture:** Personas are prompt sketches in `app/modules/agent/personas.py`. The assignment is a Redis hash that Module 2 owns (the engagements table is Module 4's). The graph pins the persona in the conversation's state at its first draft. `ConversationService` subscribes to `case.control` and, through a Redis index of each engagement's conversations, resolves or restarts the right graph threads.

**Tech stack:** as before (FastAPI, LangGraph, redis-py/fakeredis, pytest). Light only: the stub drafter, fakeredis, no Docker, no model.

## Global Constraints
- Nothing is sent without an officer decision. A cancel never sends, and a redraft only produces a new pending draft.
- Shared-contract changes are additive only: `DraftPending.persona` is optional; `DraftOutcomeKind` gains `cancelled`. They are listed in progress.md "Waiting on the team".
- Every officer action carries an officer ID. A cancel's `DraftOutcome.officer_id` is the `CaseControl.issued_by`.
- Console JS keeps building DOM with `el()` only (no innerHTML).

## Review Focus
- A `case.control` entry redelivered after a crash: it must not cancel or redraft twice, and must not lose the cancel outcome.
- Resume when the officer replied last (no new suspect message): there is nothing to answer, so no draft.
- Approving the old draft after it was cancelled: `stale_decision`, never a send.
- A persona changed mid-conversation: the existing conversation keeps its persona, and new ones use the new one.
- An unknown persona id in the PUT body: 422, and nothing stored.

---

### Task 1: Personas
**Files:**
- Create: `backend/app/modules/agent/personas.py`, `backend/tests/modules/agent/test_personas.py`
- Modify: `prompts.py` (PERSONA_DEFAULT = persona_prompt("default"), same text as before); `drafter.py` (`draft(turns, missing=None, persona=None)`); `stores.py` (`PersonaStore`, `RedisPersonaStore`, hash `persona:engagement`); `graph.py` (`AgentDeps.personas`, state `persona_id`, `DraftPending.persona`); `schemas/drafts.py` (`persona: str | None = None`); `api/deps.py`, `api/engagements.py` (`persona` in the engagement JSON, `GET /api/personas`, `PUT /api/engagements/{id}/persona`); `cli.py` wiring; console `app.js` (persona select on the engagement card, persona label on the draft panel).

**Interfaces:**
- Produces: `Persona(id, label, sketch)`, `PERSONAS: dict[str, Persona]`, `DEFAULT_PERSONA = "default"`, `persona_prompt(persona_id: str) -> str` (raises `KeyError` for an unknown id); `RedisPersonaStore(r).get(engagement_id) -> str` (default when unset) and `.set(engagement_id, persona_id)` (raises `ValueError` for an unknown id).

Tests (written first, watched failing):
- `persona_prompt("default") == PERSONA_DEFAULT` (the text is unchanged); every persona prompt contains the safety rules; an unknown id raises KeyError.
- The store returns the default when unset, round-trips a valid id, and rejects an unknown one.
- Graph: the first draft uses the engagement's persona and the draft carries `persona`; after the engagement's persona changes, the same conversation keeps its own and a new conversation gets the new one.
- API: `GET /api/personas` lists all five; the PUT sets the persona and the engagement JSON shows it; an unknown persona gives 422; an unknown engagement gives 404; a blank officer ID gives 422.

### Task 2: React to case.control
**Files:**
- Modify: `stores.py` (`ConversationIndex`, `RedisConversationIndex`, set `engagement:{id}:conversations`); `graph.py` (review cancel branch → END, `cancel_pending`, `redraft`, Outcome `cancelled`); `service.py` (index on inbound, `CASE_CONTROL` stream after `MSG_INBOUND`, `_control`); `schemas/drafts.py` (`cancelled`); `views.py` (`classify_drafts(..., cancelled=())`, status `cancelled`); `api/deps.py` (passes the cancelled draft ids); `cli.py` wiring; console `app.js` outcome text.
- Test: `backend/tests/modules/agent/test_control.py`, plus additions to `test_streams.py`.

**Interfaces:**
- Produces: `waiting_draft(graph, conversation_id) -> dict | None`, `cancel_pending(graph, conversation_id) -> Outcome | None`, `redraft(graph, manual, conversation_id) -> Outcome | None`.
- Ruling (while executing): the lookup was split out of `cancel_pending` into `waiting_draft`, so the service can publish the `cancelled` outcome *before* it cancels. A crash in between then gives a duplicate outcome on redelivery, never a lost one.
- Ruling: the test file is named `test_case_control.py`, because `tests/schemas/test_control.py` already exists and pytest needs unique module names.

Tests (written first, watched failing):
- On pause, take-over or terminate, a pending draft is cancelled and one `DraftOutcome(outcome="cancelled", officer_id=issued_by)` is published; approving it afterwards gives `stale_decision` and sends nothing.
- A redelivered take-over cancels and publishes nothing more.
- On resume after a take-over in which the suspect spoke last, a new pending draft replies to that suspect message, and the drafter saw the officer's take-over turns.
- On resume when the officer replied last, there is no draft; on a second resume, no second draft.
- The `case.control` stream is only subscribed when an index is given, and it is ordered after `msg.inbound`.
- `classify_drafts` marks cancelled drafts `cancelled`, not `pending`.

### Closing
- [ ] The full `pytest` run is green.
- [ ] Browser check in dev mode: pick a persona; send a message; Take over (the draft disappears); type an officer reply; suspect message; Resume AI (a fresh STUB draft appears).
- [ ] progress.md and README updated; commit (no attribution line); no push unless asked.
