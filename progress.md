# Thoondil progress

The running record of what is built, what is left and what is waiting on the team. Update it whenever work lands.

**Project:** Thoondil, an AI honeypot for cyber-fraud investigation (TN Police Hackathon 2026)
**Abstract due:** 27 Dec 2026
**This repo:** the shared `contracts/` package and Module 2 (the conversation agent and officer console)
**Last updated:** 20 Dec 2026, at commit `3228fb3` on `main` and `day1-foundation`

## At a glance

| Area | Status |
|---|---|
| Docker Compose infra (Postgres, Redis, Ollama in the `llm` profile) | ✅ Written; ⏳ not run yet (needs a Docker-capable laptop) |
| `contracts/` shared package | ✅ Done (55 tests) |
| Officer console (front end and API) | ✅ Done; checked in the browser |
| Drafters (stub, Ollama with Qwen3 8B) | ✅ Stub runs here; ⏳ Qwen3 untested (teammate laptop) |
| LangGraph conversation agent with officer approval | ✅ Done |
| Redis runner, dev mode, CLI | ✅ Done |
| Postgres integration tests (`pytest -m integration`) | ⏳ Written; not run yet (needs Docker) |
| Real-model end-to-end smoke test | ⏳ To do on a teammate laptop |
| Team agreement on contract decisions | ❓ Pending team sync |

126 tests pass on the light laptop (`.venv\Scripts\python -m pytest`). The 2 Postgres tests are skipped by default.

## Completed

### Day 1 (20 Dec 2026): foundation
Plan: [docs/superpowers/plans/2026-12-20-day1-foundation-conversation-agent.md](docs/superpowers/plans/2026-12-20-day1-foundation-conversation-agent.md)

- **Infrastructure:** `docker-compose.yml` with Postgres 16, Redis 7 (stream entries survive a restart) and Ollama with a one-shot `qwen3:8b` pull under the `llm` profile. All ports are bound to `127.0.0.1`. A provisional `engagements` table is in `infra/postgres/init.sql`.
- **`contracts/` (`thoondil_contracts`):**
  - NormalizedMessage v1 (Module 1's schema), OutboundRequest, DraftPending and DraftDecision.
  - Indicator and IndicatorsExtracted (from Module 3), CorrelationHit (from Module 3), and CaseControl.
  - The engagement state list and its allowed transitions; the AI may send only while `active`.
  - SHA-256 helpers, including Module 1's hash-chain link, and prefixed ULID ids.
  - The shared outbound rule (text only, no links) and the Redis stream envelope (`payload` field).
  - The topic names, including the new `draft.pending` and `draft.decision`.
- **Officer console** (`python -m thoondil_conversation dev` → <http://127.0.0.1:8765>):
  - engagements with pause, resume, take over and terminate;
  - the conversation list and transcript;
  - a "send as suspect" simulator;
  - draft review: approve, edit-and-approve, or reject.
  - Simulated messages and stub drafts are labelled. Suspect text is never parsed as HTML.
- **Conversation agent:**
  - One LangGraph thread per conversation: ingest → check the engagement is active → draft → wait for the officer → dispatch.
  - Dispatch re-checks the engagement state and the content rule.
  - A newer suspect message supersedes a pending draft.
  - Redelivered messages are not drafted twice.
  - A failed draft or dispatch is retried, never dropped.
- **Runner:** a Redis Streams consumer group. It acks an entry only after handling it, retries with backoff when the drafter, Redis or Postgres is down, and moves bad payloads to `deadletter.conversation`.
- **CLI:** `dev` (in-memory, no Docker or LLM), `run` (live agent), `console` (live console), `seed-engagement` and `set-state`.

## Yet to do

### Teammate laptop (LLM- and Docker-capable): see the README "Teammate laptop" section
- [ ] `docker compose --profile llm up -d` and confirm `qwen3:8b` pulled.
- [ ] Run `pytest -m integration` (Postgres engagement repository; the checkpointer keeps a pending draft across a restart).
- [ ] End-to-end with Qwen3: simulate a Tanglish message. Check the draft is short, in the same language, has no links, and arrives in about 60 s or less. Then approve and check the `msg.outbound.request` entry.
- [ ] Measure the draft time on CPU and GPU; decide `qwen3:8b` vs `qwen3:4b`.

### Module 2 next steps (no team day-plan found yet, so this order is a proposal)
- [ ] Tune the persona prompt (currently a placeholder) on real Tanglish and Tamil scam scripts.
- [ ] Use `indicators.extracted` from Module 3 (wait up to about 5 s) to fill objective slots so the agent never re-asks.
- [ ] Respect `platform.capability` (send window, rate budget) before dispatch.
- [ ] Report the agent's outcome (sent, stale, blocked) back to the console. The console currently says "Sent to the dispatcher" without confirmation.
- [ ] Consume `case.control` from Module 4 (today the console writes the state directly).
- [ ] Read `msg.outbound.recorded` to replace the "approved" AI turn with the actually-sent one.
- [ ] Docker image for the conversation service.

### Known gaps (accepted for the prototype)
- The officer ID is typed in by hand and the console has no login. It is reachable only from this computer; Module 4's roles should replace this.
- While the model is down, officer decisions wait behind the failed message.
- The console re-reads entire streams every 2 s.
- The live console can inject simulated messages into the real `msg.inbound` (labelled `simulated: true`). Module 3 should skip those.

## Waiting on the team

- [ ] **Engagement states:** confirm Module 4's list; Module 1's "Manual" maps to `taken_over`.
- [ ] **CorrelationHit field:** `decision` (Module 3's JSON) vs `state` (Module 3's model). The repo uses `decision`.
- [ ] **OutboundRequest:** Module 2's 8 fields plus `case_ref` and `engagement_id`.
- [ ] **New topics:** `draft.pending` (Module 2 → console and Module 4) and `draft.decision` (console and Module 4 → Module 2).
- [ ] **`engagements` table:** Module 4 owns it and should replace the provisional `infra/postgres/init.sql`.
- [ ] **Missing documents:** share the Module 2 design doc and the team day-plan if they exist.
- [ ] **GitHub default branch:** set it to `main` (Settings → General → Default branch).

## Log

| Date | What happened |
|---|---|
| 20 Dec 2026 | Day 1 plan written and executed. Contracts, officer console, agent, runner and CLI built. 126 tests pass. Pushed to GitHub as `day1-foundation` and `main`. |
