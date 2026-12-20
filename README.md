# Thoondil

An AI honeypot for cyber-fraud investigation (TN Police Hackathon 2026). This repo holds the shared `contracts` package and **Module 2, the conversation agent**. The agent reads suspect messages from `msg.inbound` and drafts a reply. The reply reaches `msg.outbound.request` only after an officer approves it in the console.

```
contracts/                 shared Pydantic models every module installs (thoondil_contracts)
services/conversation/     Module 2: officer console, LangGraph agent, Redis runner
infra/postgres/init.sql    provisional engagements table (Module 4 owns the real one)
docker-compose.yml         postgres + redis; ollama under the "llm" profile
docs/superpowers/plans/    implementation plans
```

## Light laptop (no Docker, no LLM)

Everything here runs in one process over an in-memory Redis, with a stub drafter that returns canned replies:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e contracts[dev] -e services/conversation[dev]
.venv\Scripts\python -m thoondil_conversation dev
```

Open <http://127.0.0.1:8765>. Then:

1. Enter an officer ID.
2. Send a simulated suspect message.
3. Approve, edit or reject the STUB draft.

Tests that need no Docker:

```powershell
.venv\Scripts\python -m pytest contracts services/conversation -m "not integration"
```

## Teammate laptop (LLM-capable)

1. Give Docker Desktop at least 8 GB of memory. Stop any natively running Ollama, because it also uses port 11434.
2. Copy `.env.example` to `.env` and keep `DRAFTER=ollama`.
3. Start the infrastructure and pull Qwen3 8B (the first pull is about 5 GB):

   ```powershell
   docker compose --profile llm up -d
   docker compose logs -f ollama-pull
   ```

4. Seed an engagement, then start the agent and the console in two terminals:

   ```powershell
   .venv\Scripts\python -m thoondil_conversation seed-engagement --id eng_demo --case-ref TNCCPS/2026/DEMO --state active
   .venv\Scripts\python -m thoondil_conversation run
   .venv\Scripts\python -m thoondil_conversation console
   ```

5. Run the end-to-end check:
   1. Simulate a Tanglish suspect message. A Qwen3 draft (short, same language, no link) should appear within about 60 s.
   2. Approve it. `msg.outbound.request` gets an entry with `approved_by`.
   3. Restart `run` while a draft is pending, then approve. It is still sent, because the Postgres checkpointer kept it.
6. Run the integration tests:

   ```powershell
   .venv\Scripts\python -m pytest -m integration
   ```

## Rules the agent enforces

- It drafts and sends only while the engagement is `active`.
- Every outbound request carries the approving officer (`approved_by`).
- Outbound text is text only: no links and no files. This is checked when the draft is made and again on the officer's edit.
- Simulated messages, stub drafts and dev mode are labelled in the console.
