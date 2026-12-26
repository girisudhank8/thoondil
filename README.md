# Thoondil

An AI honeypot for cyber-fraud investigation (TN Police Hackathon 2026). The backend is one FastAPI app with a folder per module. **Module 2, the conversation agent,** is built today. It reads suspect messages from `msg.inbound` and drafts a reply. The reply reaches `msg.outbound.request` only after an officer approves it in the console.

```
backend/
  app/
    main.py              FastAPI app: mounts the routers and the officer console
    config.py            settings from .env (pydantic-settings)
    db.py                Postgres connections
    models/              tables: engagement.py (+ engagements.sql, provisional; Module 4 owns it)
    schemas/             shared Pydantic message models every module uses (NormalizedMessage, ...)
    api/                 HTTP routes only, thin: engagements, conversations, drafts, meta
                         (suspects.py is empty, for Module 3)
    modules/
      connectors/        Module 1: Telegram bot, and the send guard every connector uses
      agent/             Module 2: LangGraph agent, prompts, drafters, runner, CLI, officer console
      profiling/         Module 3: extraction and profiles (only a DEV stand-in extractor today)
      browser_agent/     Module 4: browser agent for websites, and the demo case
  tests/                 mirrors app/: schemas/, api/, models/, modules/agent/, modules/profiling/
  requirements.txt
  .env.example
frontend/                Module 4 dashboard (Vite + React); /api is proxied to the backend
test_shops/              Shop C, a fake site we own for testing the browser agent
docs/                    implementation plans
docker-compose.yml       postgres + redis; ollama under the "llm" profile
progress.md              what is done, what is left, what waits on the team
```

Run every backend command from `backend/`. Who owns what, and the contract between modules: [TEAMWORK.md](TEAMWORK.md).

## Light laptop (no Docker, no LLM)

Everything here runs in one process over an in-memory Redis, with a stub drafter that returns canned replies:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
cd backend
..\.venv\Scripts\python -m app dev
```

Open <http://127.0.0.1:8765>. Then:

1. Enter an officer ID.
2. Send a simulated suspect message, for example `Pay 500 to quickdeals@okaxis, WhatsApp wa.me/919876543210`.
3. Approve, edit or reject the STUB draft. The panel then says what the agent actually did (sent, or why not).
4. Check **Case notes**: what the suspect has revealed so far, what is still unknown, and the platform's send window. In dev mode a stand-in extractor fills it (marked DEV); Module 3 replaces it.
5. Click **Take over** on `eng_demo`. The pending draft is cancelled, and the draft panel becomes an officer reply box: what you type is sent as an officer message. Click **Resume AI**: if the suspect spoke last, the AI drafts a fresh reply straight away, knowing what you said.
6. Pick a **Persona** on the engagement (college student, homemaker, retired employee, ...). New conversations are drafted as that persona; a conversation already under way keeps its own.

Reply-quality check with the stub (the Tamil-script scenarios fail `script_match`, because the stub only answers in English):

```powershell
..\.venv\Scripts\python -m app eval --drafter stub
```

Practice against a simulated scammer. Each chat gets a score out of 100, and `experiment` compares agent behaviours on the same scammers. Both run in memory with placeholder replies, so they are free:

```powershell
..\.venv\Scripts\python -m app simulate --out practice.md
```

```powershell
..\.venv\Scripts\python -m app experiment --out experiment.md
```

Add `--drafter groq` for real AI replies, and `--scammer model` to let Groq word the scammer's lines too. A run stops after 40 model requests unless you change `--max-requests`. The scammer's habits are our own assumptions, so scores compare versions of the agent; they do not prove how real scammers behave.

In the console, **Practice chat** runs one such chat. **Officer lessons** lists what the agent could learn from your edits, and from rejections with a reason. Test a lesson, then click **Use**.

Tests (Docker-backed `integration` tests are skipped by default):

```powershell
..\.venv\Scripts\python -m pytest
```

## Frontend (Module 4 dashboard)

Needs Node.js. With the backend running on port 8765:

```powershell
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. It has four tabs: Overview, Links, Conversations and Identifiers. Approving drafts stays in the officer console on port 8765.

### Demo with a sample case

An invented case, marked as simulated, fills every chart. It runs in memory, so it needs no Docker and no LLM. From `backend\`:

```powershell
..\.venv\Scripts\python -m app.modules.browser_agent demo
```

Start the frontend as above and sign in with any officer ID and the code `thoondil-demo`. Outside the demo, set `DASHBOARD_ACCESS_CODE` in `backend\.env`. Until you do, nobody can sign in.

The sign-in covers the dashboard's own data and match decisions. The officer console on port 8765 still has no login, so keep that port on this computer.

## Browser agent and Shop C (Module 4)

Shop C is a fake job portal we own. A teammate plays the scammer at `/admin`, and can also make the site show a CAPTCHA, login or payment step to test the stops.

```powershell
..\.venv\Scripts\python -m pip install -r app\modules\browser_agent\requirements.txt
..\.venv\Scripts\python -m playwright install chromium
..\.venv\Scripts\python ..\test_shops\shop_c\app.py                 # terminal 1: http://127.0.0.1:8770
..\.venv\Scripts\python -m app.modules.browser_agent demo --shop     # terminal 2, in memory
```

With Redis and Postgres, use `run` in place of `demo --shop`. Set `WEBSITE_ENGAGEMENT_ID=eng_shop_c` in `.env`, then create the engagement:

```powershell
..\.venv\Scripts\python -m app seed-engagement --id eng_shop_c --case-ref TNCCPS/2026/0142 --platform website --target http://127.0.0.1:8770
```

The browser opens only the engagement's target address. After a stop it does nothing more until an officer checks the page and restarts it. Screenshots, page copies and their SHA-256 hashes are saved in `backend\.browser_agent\<engagement>\evidence`.

## Telegram bot (Module 1)

1. Create a bot with @BotFather. In `backend\.env`, set `TELEGRAM_BOT_TOKEN` to its token and `TELEGRAM_ENGAGEMENT_ID=eng_telegram`.
2. With Redis and Postgres up, create the engagement from `backend\`, then start the bot:

   ```powershell
   ..\.venv\Scripts\python -m app seed-engagement --id eng_telegram --case-ref TNCCPS/2026/0142 --platform telegram
   ..\.venv\Scripts\python -m app.modules.connectors
   ```

It handles private chats that the other person started, and text and captions only. A photo, sticker or voice note without a caption reaches the officer as a blank message; the original update is kept in Redis under `raw:telegram`.

- **Start the bot once before you share its link.** In our test, messages sent before its very first start never arrived. After that, Telegram keeps messages for up to 24 hours while the bot is off.
- **Run it on one computer at a time.** With a second copy running, Telegram keeps cutting both off, and the log says `Conflict`.

## Real model through Groq (any laptop with internet)

Groq runs the model on its own servers, so no GPU is needed. **Suspect text and drafts leave this computer, so use it with test conversations only.** For real case data, use the local model in the next section.

1. Copy `backend\.env.example` to `backend\.env`. Create a key at <https://console.groq.com/keys>, paste it after `GROQ_API_KEY=`, and set `DRAFTER=groq`. Git ignores `.env`; never commit the key.
2. From `backend\`, check reply quality:

   ```powershell
   ..\.venv\Scripts\python -m app eval --drafter groq --out eval-groq.md
   ```

   To compare models, change `GROQ_MODEL` (for example to `qwen/qwen3.8-27b`) and run it again.
3. For the live agent, start Postgres and Redis from the repo root with `docker compose --env-file backend\.env up -d`. Then follow step 4 onwards of the next section, with Groq drafts in place of Qwen3 ones.

Groq limits requests per minute and per day (100 a day per model on the free plan, seen on 25 Dec 2026). If the limit is reached, set `GROQ_MODEL=openai/gpt-oss-20b`: it has its own allowance, and slightly weaker Tanglish. When a limit is reached, the message waits and gets its draft when Groq allows it again. Approvals, Pause and other chats go on meanwhile.

## Teammate laptop (local model through Ollama)

1. Give Docker Desktop at least 8 GB of memory. Stop any natively running Ollama, because it also uses port 11434.
2. Copy `backend\.env.example` to `backend\.env` and keep `DRAFTER=ollama` (the default). On a 4 GB GPU, `LLM_MODEL=qwen2.5-coder:3b` works as a stopgap. Avoid Ollama's `qwen3:4b`: it is a thinking-only version that writes its reasoning instead of a reply.
3. Start the infrastructure and pull Qwen3 8B (the first pull is about 5 GB). Run this from the repo root; `--env-file` makes Compose read `backend\.env`:

   ```powershell
   docker compose --env-file backend\.env --profile llm up -d
   docker compose logs -f ollama-pull
   ```

4. From `backend\`, seed an engagement, then start the agent and the console in two terminals:

   ```powershell
   ..\.venv\Scripts\python -m app seed-engagement --id eng_demo --case-ref TNCCPS/2026/DEMO --state active
   ..\.venv\Scripts\python -m app run
   ..\.venv\Scripts\python -m app console
   ```

5. Run the end-to-end check:
   1. Simulate a Tanglish suspect message. A Qwen3 draft (short, same language, no link) should appear within about 60 s.
   2. Approve it. `msg.outbound.request` gets an entry with `approved_by`.
   3. Restart `run` while a draft is pending, then approve. It is still sent, because the Postgres checkpointer kept it.
6. Run the integration tests:

   ```powershell
   ..\.venv\Scripts\python -m pytest -m integration
   ```

7. Run the reply-quality check against Qwen3 and share the report:

   ```powershell
   ..\.venv\Scripts\python -m app eval --drafter ollama --out eval-qwen3.md
   ```

## Rules the agent enforces

- It drafts and sends only while the engagement is `active`.
- It does not send when Module 1 reports the platform's reply window is closed, a template is required, or the message budget is used up. If Module 1 has reported nothing, it sends, and Module 1's guard checks again.
- It steers each reply toward the first objective still unknown: payment details, then other contact, website or app, names and company, location.
- Every outbound request carries the approving officer (`approved_by`). While an engagement is taken over, only officer-typed replies go out (`origin: human_manual`), under the same content rule.
- Outbound text is text only: no links and no files. This is checked when the draft is made and again on the officer's edit.
- Pause, take-over and terminate cancel any draft still waiting for approval, so an old draft cannot be approved later.
- Every persona shares the same safety rules: a persona changes who is talking, never what the agent may do.
- Simulated messages, stub drafts and dev mode are labelled in the console.
