# Thoondil

An agentic AI honeypot for cyber-fraud investigation, built for the TN Police Hackathon 2026 (PS 3: Agentic AI-Powered Interactive Honeypots for Cybercrime Suspect Identification and Profiling).

A suspect messages an account the police control. The AI drafts a reply, and nothing is sent until an officer approves it. Thoondil pulls out UPI IDs, phone numbers, bank accounts and links, and shows when the same one turns up in another chat. The officer confirms or rejects each match.

## What works today

| Part | Status |
|---|---|
| Conversation agent and officer console | Working: approve, edit, reject, pause, take over, resume, personas |
| Telegram bot | Working, tested with a real bot |
| Browser agent for websites | Working on Shop C, a fake job portal we own. It stops at a CAPTCHA, login or payment step |
| Extraction and matching | Working: UPI IDs, phones, emails, bank accounts, IFSC codes and links, in the text or in a QR code |
| Investigator dashboard | Working: overview, links, conversations and identifiers |
| Evidence packs | Working: a ZIP per conversation that shows any later change |
| Scam warnings | Working: posters in English and Tamil. A Tamil speaker still has to review the wording |
| "Is this a scam?" page | Working: anyone can paste a message and get an answer in English or Tamil |
| Officer training | Working: practise on a simulated scammer and get a score |
| Gang roles | Working: shows which linked accounts seem to recruit, collect money or threaten |
| Telegram voice notes | Working with a stand-in for Telegram: kept as evidence, and written down if you switch that on. Tamil speech is not tested |

What is not built yet is under [Known limitations](#known-limitations).

## Set up

You need:

- **Git**
- **Python 3.11 or 3.12**
- **Node.js 20.19 or newer in version 20, or 22.12 or newer** (dashboard only)
- **Docker Desktop** (live system only, not the demo)

The commands are for Windows PowerShell. On macOS or Linux, create the environment with `python3 -m venv .venv`, write `.venv/bin/python` in place of `.venv\Scripts\python`, and use `/` in paths.

```powershell
git clone https://github.com/girisudhank8/thoondil.git
cd thoondil
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
```

If you have Python 3.11, write `py -3.11` instead. **Run every backend command below from the `backend` folder.**

## Quick demo (no Docker, no AI model, no accounts)

This loads an invented case, marked as simulated, into memory. Replies are canned text, not AI.

1. Terminal 1, from the repo root:

   ```powershell
   cd backend
   ..\.venv\Scripts\python -m app.modules.browser_agent demo
   ```

2. Terminal 2, from the repo root:

   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

3. **Dashboard:** open <http://localhost:5173>. Sign in with any officer ID and the code `thoondil-demo`. Open **Links** to confirm or reject a match.
   - **Evidence:** make a pack, then drop the ZIP under "Check a pack". Change any file in it and check it again.
   - **Warnings:** edit and approve a warning, then download its poster.
   - **Links**, further down: "Who seems to do what" shows the role each linked account seems to have.
   - **Training:** answer the simulated scammer yourself, then read your score and what you missed.
4. **Officer console:** open <http://127.0.0.1:8765> and enter an officer ID. Send a simulated suspect message, for example `Pay 500 to quickdeals@okaxis, WhatsApp wa.me/919876543210`, then approve, edit or reject the draft.
5. Click **Take over** to reply yourself, and **Resume AI** to hand the chat back.

Press Ctrl+C in each terminal to stop.

### The public "Is this a scam?" page

It runs on its own, away from the dashboard and the case data, and it saves nothing. From the repo root:

```powershell
cd frontend
npm run build
cd ..\backend
..\.venv\Scripts\python -m app check
```

Open <http://127.0.0.1:8770>. To show it on phones on the same Wi-Fi, add `--host 0.0.0.0` and open this computer's IP address on port 8770.

### Add the browser agent

Stop the demo first. From `backend`, install the browser once:

```powershell
..\.venv\Scripts\python -m pip install -r app\modules\browser_agent\requirements.txt
..\.venv\Scripts\python -m playwright install chromium
```

Then use two terminals, both in `backend`:

```powershell
..\.venv\Scripts\python ..\test_shops\shop_c\app.py                 # terminal 1
..\.venv\Scripts\python -m app.modules.browser_agent demo --shop     # terminal 2
```

A browser opens Shop C. Play the scammer at <http://127.0.0.1:8770/admin>, where you can also make the shop show a CAPTCHA, login or payment step. After a stop the browser does nothing more until an officer checks the page and restarts it.

Screenshots, page copies and their SHA-256 hashes are saved in `backend\.browser_agent\<engagement>\evidence`.

## Live system

This uses Redis, Postgres, an AI model and a real Telegram bot. Use test accounts only.

### 1. Settings

From the repo root:

```powershell
copy backend\.env.example backend\.env
```

Edit `backend\.env`. Git ignores this file; never commit it.

| Setting | What to put |
|---|---|
| `DRAFTER` | `groq`, `ollama` or `stub` (canned replies). See step 2 |
| `GROQ_API_KEY` | Your key, if you use Groq |
| `SPEECH` | `off` (the default) or `groq`. With `groq`, voice notes are sent to Groq to be written down, so use it for test conversations only. The free limit is about 100 a day |
| `DASHBOARD_ACCESS_CODE` | A code you choose. Until it is set, nobody can sign in to the dashboard |
| `TELEGRAM_BOT_TOKEN` | The token @BotFather gives you when you create a bot |
| `TELEGRAM_ENGAGEMENT_ID` | `eng_telegram` |
| `WEBSITE_ENGAGEMENT_ID` | `eng_shop_c`, if you run the browser agent |
| `POSTGRES_PASSWORD` | Optional. If you change it, change it inside `DATABASE_URL` too |

### 2. AI model and databases

Choose one, and start Docker Desktop first. Run these from the repo root.

**Groq: any laptop with internet.** Suspect text and drafts leave this computer, so use it for test conversations only. Create a key at <https://console.groq.com/keys> and set `DRAFTER=groq`. Then start the databases:

```powershell
docker compose --env-file backend\.env up -d
```

**Ollama: the model stays on this computer.** Keep `DRAFTER=ollama`. Give Docker at least 8 GB of memory, and close any other running Ollama. The first start downloads Qwen3 8B, about 5 GB:

```powershell
docker compose --env-file backend\.env --profile llm up -d
docker compose logs -f ollama-pull
```

We have not tested `qwen3:8b` yet. On a 4 GB GPU, `LLM_MODEL=qwen2.5-coder:3b` runs, but its replies are weak. Avoid Ollama's `qwen3:4b`: it writes its reasoning instead of a reply.

### 3. Create the engagements

An engagement is one approved operation. From `backend`:

```powershell
..\.venv\Scripts\python -m app seed-engagement --id eng_telegram --case-ref TNCCPS/2026/0142 --platform telegram
..\.venv\Scripts\python -m app seed-engagement --id eng_shop_c --case-ref TNCCPS/2026/0142 --platform website --target http://127.0.0.1:8770
```

### 4. Start each part

Use one terminal per line, each in `backend`:

```powershell
..\.venv\Scripts\python -m app run                          # conversation agent
..\.venv\Scripts\python -m app console                      # officer console and API, port 8765
..\.venv\Scripts\python -m app.modules.profiling            # extraction and matching
..\.venv\Scripts\python -m app.modules.connectors           # Telegram bot
```

For the browser agent, install it as shown in the demo, then add:

```powershell
..\.venv\Scripts\python ..\test_shops\shop_c\app.py         # Shop C
..\.venv\Scripts\python -m app.modules.browser_agent run    # browser agent
```

For the dashboard, run `npm install` once and then `npm run dev` in `frontend`.

### 5. Check that it works

1. From another Telegram account, message the bot. A draft appears in the console at <http://127.0.0.1:8765>.
2. Approve it. The reply arrives in Telegram.
3. Send the same UPI ID from Telegram and from Shop C. The match appears under **Links** at <http://localhost:5173>.

About the Telegram bot:

- **Start the bot once before you share its link.** In our test, messages sent before its very first start never arrived. After that, Telegram keeps messages for up to 24 hours while the bot is off.
- **Run it on one computer at a time.** With a second copy running, Telegram keeps cutting both off, and the log says `Conflict`.
- It handles private chats that the other person started. It reads text, captions, QR codes in photos (JPEG, PNG or WebP) and voice notes, up to 10 MB each, 100 MB for each chat and 1 GB in all. A file it could not save is shown in the chat and in the evidence pack. It never downloads other files.

## If something goes wrong

| Problem | Fix |
|---|---|
| `No suitable Python runtime found` | Run `py -0` to list your versions, then use `py -3.11` or `py -3.12` |
| `No module named app` | Run the command from the `backend` folder |
| Port 5432 is in use, or the Postgres password is refused | Another Postgres is running on this computer. Stop it, then start Docker again |
| Port 8765 is in use | Stop the other console or demo |
| `engagement ... does not exist` | Run step 3 of the live system |
| Nobody can sign in to the dashboard | Set `DASHBOARD_ACCESS_CODE` in `backend\.env` |
| No matches appear | Check that `app.modules.profiling` is running |
| No drafts appear | Check that `app run` is running, and read its log. If a Groq limit is reached, the message waits and is drafted later; `GROQ_MODEL=openai/gpt-oss-20b` has its own limit |

## Tests

From `backend`:

```powershell
..\.venv\Scripts\python -m pytest                   # needs no Docker
..\.venv\Scripts\python -m pytest -m integration    # needs Postgres running
```

The browser agent's tests are skipped until you install it. From `frontend`, run `npm test`.

Check reply quality on fixed scam messages, or practise against a simulated scammer:

```powershell
..\.venv\Scripts\python -m app eval --drafter groq --out eval-groq.md
..\.venv\Scripts\python -m app simulate --out practice.md
..\.venv\Scripts\python -m app experiment --out experiment.md
```

`simulate` and `experiment` use placeholder replies unless you add `--drafter groq`. They stop after 40 model requests unless you change `--max-requests`. The scammer's habits are our own assumptions, so the scores compare versions of the agent and do not prove how real scammers behave.

## Safety rules in the code

- The agent drafts only while an engagement is `active`. Every reply carries the officer who approved it.
- Pause, take-over and terminate cancel any draft still waiting for approval.
- Replies are text only: no links and no files. This is checked on the draft, on the officer's edit and again just before sending.
- The browser opens only the engagement's approved address.
- A persona changes who is talking, never what the agent may do.
- A match is a lead, not proof of identity.
- Simulated messages, canned replies and demo mode are labelled on screen.

## Evidence packs

A pack holds a printable report, the records exactly as stored, the original messages, photos and voice notes, and a page of facts for the certificate under section 63(4) of the Bharatiya Sakshya Adhiniyam, 2023. That page is not the certificate: use the official form and have a legal officer check it.

Every file and record has a SHA-256 hash. The dashboard also keeps the hash of each pack's file list, so it can tell a changed pack from the original.

A pack shows changes made **after** it was created. Someone who controls the Redis server could change records before that, and could change the kept hash too. For real use, store the ZIP hash somewhere else as well, such as the case diary.

## Known limitations

- Telegram is the only live messaging platform. WhatsApp, Messenger, Instagram and X are not built.
- The browser agent has been tested on one website, Shop C.
- The evidence report is an HTML page to print or save as PDF. There is no CSV or XLSX export.
- Names, places and crypto wallets are not extracted from text yet. A name inside a payment QR code is.
- Stickers are not read. The officer sees that something without text arrived.
- What the software hears in a voice note can be wrong, so listen before relying on it. Only phone and bank account numbers are taken from speech. UPI IDs and links come out split or misspelt.
- Voice notes were tested with computer-made Indian English speech. Tamil speech and a real bot are not tested yet.
- The "Is this a scam?" page uses fixed rules, not AI, and can miss a scam. When it finds nothing it says it can't tell.
- Gang roles come from the words an account used. They are leads, not proof.
- The officer sees what a photo's QR code says, but not the photo itself. The photo is in the evidence pack.
- QR codes were tested with made-up photos and a stand-in for Telegram, not yet with a real bot.
- The officer console on port 8765 has no login, so keep that port on this computer. The dashboard has one shared access code.

## Project layout

```
backend/app/
  main.py, config.py     FastAPI app and settings
  api/                   HTTP routes
  schemas/               message formats every module shares
  models/                engagements table
  modules/connectors/    Module 1: Telegram bot and the send guard
  modules/agent/         Module 2: conversation agent and officer console
  modules/profiling/     Module 3: extraction and matching
  modules/browser_agent/ Module 4: browser agent and the demo case
backend/tests/           mirrors app/
frontend/                Module 4: investigator dashboard (React)
test_shops/shop_c/       Shop C, our fake job portal
docker-compose.yml       Postgres and Redis; Ollama under the "llm" profile
```

The modules exchange messages over Redis Streams. Who owns what, and the contract between modules: [TEAMWORK.md](TEAMWORK.md). Progress so far: [progress.md](progress.md).
