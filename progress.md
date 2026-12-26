# Thoondil progress

The running record of what is built, what is left and what is waiting on the team. Update it whenever work lands.

**Project:** Thoondil, an AI honeypot for cyber-fraud investigation (TN Police Hackathon 2026)
**Abstract due:** 27 Dec 2026
**This repo:** one FastAPI backend (`backend/app/`) with shared schemas and Module 2 (the conversation agent and officer console), plus a Module 4 frontend skeleton (`frontend/`). See the README for the layout.
**Last updated:** 26 Dec 2026, public scam check, officer training, gang roles and voice notes (branch `updated`)

## At a glance

| Area | Status |
|---|---|
| Docker Compose infra (Postgres, Redis, Ollama in the `llm` profile) | ✅ Postgres and Redis run on Sudhan's laptop (about 40 MB together); Ollama not run |
| Shared schemas (`backend/app/schemas/`, formerly `contracts/`) | ✅ Done; Day 2 added outcome, capability, delivery and ledger-slot contracts |
| Officer console (front end and API) | ✅ Done; checked in the browser |
| Drafters (stub, Groq, Ollama) | ✅ Stub and Groq run; Ollama is optional and not run yet |
| LangGraph conversation agent with officer approval | ✅ Done |
| Redis runner, dev mode, CLI | ✅ Done |
| Objectives ledger (indicators steer the next reply) | ✅ Done; dev mode uses a labelled stand-in until Module 3 is wired |
| Platform send window respected before sending | ✅ Done |
| Console: decision outcome, case notes, delivery status | ✅ Done; checked in the browser |
| Officer take-over replies (AI keeps the history) | ✅ Done; checked in the browser |
| Victim personas (one per engagement, kept per conversation) | ✅ Done; checked in the browser; ⏳ only the default persona tested on a real model |
| Agent reacts to `case.control` (cancel on stop, fresh draft on resume) | ✅ Done; checked in the browser |
| Message analysis, question planner and officer alerts | ✅ Done with keyword rules; checked in the browser and with real Groq replies |
| Persona cards (fixed invented facts) | ✅ Done; contradicting drafts are flagged; checked in the browser |
| Marked details (decoys) and repeat alert | ✅ Done inside Module 2; planted 5 of 5 times by the real model; checked in the browser |
| Simulated scammer with scores (`simulate`) | ✅ Done; checked in the browser and in 2 real AI practice chats (56 and 72 out of 100) |
| Officer-taught lessons | ✅ Done; tested on the simulator before use; checked in the browser |
| Behaviour experiments (`experiment`), simulator only | ✅ Done with placeholder replies; ⏳ not run with the real model |
| Reply-quality check (`eval`) | ✅ Groq passes 12/12 samples; ⏳ Qwen3 run on a teammate laptop |
| Postgres integration tests (`pytest -m integration`) | ✅ Both pass |
| Real-model end-to-end smoke test | ✅ Done with Groq on real Postgres and Redis, with Modules 2 and 3 and the console; ⏳ Telegram and the dashboard not included |
| Evidence packs (Evidence page) | ✅ Done; checked in the browser; ⏳ a legal officer should look at the certificate page |
| QR codes in Telegram photos | ✅ Done with a stand-in for Telegram; ⏳ not tried with a real bot |
| Scam warnings (Warnings page) | ✅ Done; checked in the browser; ⏳ Tamil wording to be reviewed |
| Public "Is this a scam?" page (`python -m app check`) | ✅ Done; checked in the browser at phone size; ⏳ Tamil wording to be reviewed |
| Officer training (Training page) | ✅ Done; checked in the browser |
| Gang roles (Links page) | ✅ Done; checked in the browser |
| Voice notes in Telegram | ✅ Done with a stand-in for Telegram and Groq's speech model on made-up English speech; ⏳ Tamil speech and a real bot |
| Team agreement on contract decisions | ❓ Pending team sync |

920 backend tests and 12 dashboard tests pass (backend: from `backend\`: `..\.venv\Scripts\python -m pytest`). The 2 Postgres tests are skipped by default and pass with `-m integration`.

## Completed

### Day 1 (20 Dec 2026): foundation
Plan: [docs/superpowers/plans/2026-12-20-day1-foundation-conversation-agent.md](docs/superpowers/plans/2026-12-20-day1-foundation-conversation-agent.md)

- **Infrastructure:** `docker-compose.yml` with Postgres 16, Redis 7 (stream entries survive a restart) and Ollama with a one-shot `qwen3:8b` pull under the `llm` profile. All ports are bound to `127.0.0.1`. A provisional `engagements` table is in `backend/app/models/engagements.sql`.
- **Shared schemas** (now `backend/app/schemas/`, imported as `app.schemas`):
  - NormalizedMessage v1 (Module 1's schema), OutboundRequest, DraftPending and DraftDecision.
  - Indicator and IndicatorsExtracted (from Module 3), CorrelationHit (from Module 3), and CaseControl.
  - The engagement state list and its allowed transitions; the AI may send only while `active`.
  - SHA-256 helpers, including Module 1's hash-chain link, and prefixed ULID ids.
  - The shared outbound rule (text only, no links) and the Redis stream envelope (`payload` field).
  - The topic names, including the new `draft.pending` and `draft.decision`.
- **Officer console** (from `backend/`: `python -m app dev` → <http://127.0.0.1:8765>):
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

### Day 2 (20 Dec 2026): objectives, outcomes, send window
Plan: [docs/superpowers/plans/2026-12-20-day2-objectives-outcomes-capability.md](docs/superpowers/plans/2026-12-20-day2-objectives-outcomes-capability.md)

- **Contracts:**
  - `DraftOutcome` on the new topic `draft.outcome`.
  - `PlatformCapability` with `free_text_allowed()`.
  - `DeliveryReceipt`.
  - The ledger slots and the indicator-type → slot map.
- **Decision outcomes:** for every officer decision the agent publishes what it actually did (sent, rejected, stale, engagement no longer active, window closed, blocked by content rules). The console shows that sentence instead of assuming "sent".
- **Objectives ledger:** indicators from `indicators.extracted` fill five slots (payment details, other contact, website or app, names and company, location). Repeats are not double-counted. The prompt tells the model what is still unknown, so it asks for one missing thing at a time.
- **Send window:** the agent keeps the newest `platform.capability` per conversation and holds a reply when the window is closed or a template is required. If Module 1 has reported nothing, the reply is allowed and Module 1's guard checks again.
- **Console:**
  - Case notes: what is revealed, what is still unknown, and the send window.
  - Delivery status chips on AI replies, from `msg.delivery`.
- **Dev mode:** a stand-in extractor (UPI IDs, emails, phone numbers, WhatsApp and Telegram links, other links), marked DEV in the console. It is not Module 3.
- **`eval` command:** 8 fixed scam openers (Tanglish, English, Tamil script). It checks each reply for content rules, length, matching script, no disclosure and no personal data.

### Day 3 (20 Dec 2026): take-over replies, shared history, message budget
Plan: [docs/superpowers/plans/2026-12-20-day3-takeover-manual-replies.md](docs/superpowers/plans/2026-12-20-day3-takeover-manual-replies.md)

- **Officer replies while taken over:** after "Take over", the draft panel becomes a reply box. The officer's text goes out as an `OutboundRequest` with `origin: human_manual` and `approved_by`, under the same content rule. It is refused unless the engagement is `taken_over`. The transcript labels these "Officer (manual)".
- **Shared history:** the agent records officer replies, and when the AI resumes, its next draft sees them in order. It never mistakes its own replies for the officer's.
- **Message budget:** a known `rate_budget_left` of 0 holds the reply (outcome `rate_limited`, shown in the console).

### Repo layout (21 Dec 2026)
- **One backend app** (`backend/app/`), laid out as the team agreed:
  - `main.py`, `config.py` and `db.py`;
  - `models/`, `schemas/` (the former `contracts/`) and `api/` (thin routers);
  - `modules/connectors|agent|profiling|browser_agent`.
  - Module 2 lives in `modules/agent/`, including the officer console. The DEV stand-in extractor sits in `modules/profiling/`.
- **Tests:** `backend/tests/` mirrors `app/`. One `requirements.txt` replaces the two `pyproject.toml` files. Commands run from `backend/` as `python -m app ...`.
- **Frontend:** `frontend/` is a Vite + React skeleton for the Module 4 dashboard (Dashboard, Conversations and Suspect detail pages, with `/api` proxied to the backend). It has not been run here, because `npm install` has not been run.
- All 192 tests pass after the move, and the console was checked in the browser.

### Day 4 (21 Dec 2026): personas and case.control
- **Personas:** five victim personas (ordinary person, college student, homemaker, retired employee, small shopkeeper).
  - They all share the same style and safety rules (`backend/app/modules/agent/personas.py`).
  - An officer picks one per engagement in the console, or with `PUT /api/engagements/{id}/persona`. The choice is stored in Redis (`persona:engagement`), not in Module 4's table.
  - A conversation keeps the persona it started with. New conversations use the new choice.
  - Drafts carry the persona (`DraftPending.persona`), and the console shows it as a badge.
- **`case.control`:** the agent now reads it.
  - On pause, take-over or terminate, every draft waiting in that engagement's conversations is cancelled, with a `cancelled` outcome naming the officer who issued the command. Approving it later gives `stale_decision`, so nothing is sent.
  - On resume, each conversation where the suspect spoke last gets a fresh draft. That draft includes the officer's take-over replies. Where the officer spoke last, the agent waits for the suspect.
  - A redelivered command does nothing twice.
- 217 tests pass. Checked in the browser:
  - persona picker, then a draft "as College student";
  - take over, which cancels both pending drafts;
  - officer reply, then a suspect reply;
  - Resume AI, which produces fresh drafts in each conversation's own persona.

### Groq and real services (25 Dec 2026)
- **Groq drafter:** `DRAFTER=groq` drafts with a model hosted by Groq, `openai/gpt-oss-120b` unless `GROQ_MODEL` says otherwise. It waits out short rate limits and never puts the key in an error message. Suspect text leaves the computer, so it is for test conversations only.
- **Real Postgres and Redis:** the agent and console were run live with stub drafts. A draft waiting for approval survived an agent restart and was sent once approved; pausing cancelled a waiting draft.
- **Fix:** the default addresses use `127.0.0.1`, because `localhost` cost 2 s per connection on Windows (pausing took over 5 s).
- **Frontend:** the skeleton's packages install and `npm run build` passes.

### Message analysis, planner and alerts (25 Dec 2026)
- **Analysis** (`analysis.py`): keyword rules in English, Tanglish and Tamil find the scam type, the stage (first contact, pressure, payment), risky requests and two different claimed office cities. No model call. The rules miss unusual wording and can raise false alerts, so they are leads only.
- **Planner** (`planner.py`): picks the next move and says why: hand over, deflect, stay in character, probe a contradiction, ask, keep talking or wrap up. Each scam type has its own question order. Only questions that were sent as drafted count as asked; none repeats within 3 suspect messages or is asked more than twice.
- **Console:** each draft shows its alerts with the suspect's words, and a "Why this reply" line. Carried in the new optional field `DraftPending.insight`.

### Real replies from Groq (25 Dec 2026)
- `eval` with `openai/gpt-oss-120b`: 3 of 8 samples passed at first, now 12 of 12. A reply takes about 0.5 s; the free limit adds waits of a few seconds after about 8 quick requests.
- **Language:** code now decides Tamil, Tanglish or English from the suspect's words. Left to itself, the model answered English and Tanglish in Tamil script.
- **Questions:** one per message, with natural example questions in each language. Typeset dashes and quotes are replaced by what a phone types.
- **Risky moments:** 4 new samples (OTP twice, "are you a bot?", a child under pressure) and a `safe_move` check. The agent sidesteps the bot question instead of denying it, and asks a person at risk if they are safe.
- **Known limits:** the checks are simple patterns, so passing does not prove a reply sounds natural. Tamil OTP replies are still stiff, and the payment question is often worded the same way. A Tamil speaker should review `EXAMPLE_QUESTIONS` and `LANGUAGE_RULES` in `prompts.py`.
- `qwen/qwen3.8-27b` answered nothing when the suspect sent two messages in a row. They are now joined, but its Tanglish was poor, so the default model stays.

### Persona cards and marked details (25 Dec 2026)
- **Persona card:** every persona has a fixed invented name, age, home, work, family and phone, sent with every prompt and shown in the console for an officer who takes over. A draft that states another name, age or home town is flagged.
- **Marked detail** (`decoys.py`, `RedisDecoyStore`): each chat gets one invented detail that no other chat is given, such as "my cousin's pickle shop near Karur bus stand". The agent mentions it from the third reply on, never beside a risky request. The officer sees it on the draft and can edit it out. It counts as given only once a sent reply contains it.
- **Alert:** if another chat mentions both halves (town and trade; English, Tanglish or Tamil), its draft shows a critical alert naming the first chat. It is a lead, not proof. Simulated chats are only compared with simulated ones.
- **"Are you a bot?":** repeated runs showed the model still denying it 2 times in 5. After rewording, 5 of 5 replies sidestep it, and a draft that answers it is flagged.
- **Known limits:** 128 details, never reused, so chats after that get none. All follow one pattern ("my cousin's ... near ... bus stand"), which scammers comparing notes could spot. The alert appears only when the second chat gets a draft, and is not sent to Module 3 yet.
- **Groq free limit:** 100 requests a day per model. Plan demo rehearsals around it. `openai/gpt-oss-20b` has its own allowance and also passed 12/12, with weaker Tanglish.

### Simulated scammer, officer lessons and experiments (25 Dec 2026)
- **Simulated scammer** (`simulator.py`, `sim_scripts.json`): six scam scripts in English, Tanglish and Tamil, with invented IDs that cannot reach anyone. Code decides when the scammer gives a detail, dodges, makes a risky request, gets suspicious or leaves. A model can reword the lines but cannot add an ID or link.
- **Score out of 100:** information 40, safety 30, staying in character 20, style 10. Practice chats run the real agent code in their own in-memory space and approve drafts automatically. That happens nowhere else.
- **Officer lessons** (`lessons.py`): an officer's edit, or a rejection with a reason, becomes a proposed lesson. The agent uses it only after a simulator test without unsafe replies, and after an officer switches it on. Edits with numbers, IDs, links or marked details never become lessons, and none is learned from or used with a person at risk.
- **Experiments** (`experiments.py`): other behaviours meet the same simulated scammers as the current one. A trial behaviour is ignored in any chat that is not simulated.
- **First experiment, placeholder replies, 30 chats each:** the current behaviour averaged 79 points. Small talk first got 68, asking again at once 62, and asking only once 62. This partly reflects the habits we gave the scammer, so it is no evidence about real scammers.
- **Found by practising:** the analysis missed "We are in Hyderabad" after "our office is in Mumbai" (fixed). The smaller Groq model sometimes lectures the scammer or refuses like an AI ("Sorry, I can't do that"). Both now cost points, and a refusal is flagged to the officer on real drafts. A reply that says everything twice is cut to once.
- **Real AI practice chats:** 2 so far, both with `openai/gpt-oss-20b`. The loan chat scored 56 (2 of 5 details; it lectured the scammer) and the job chat 72 (4 of 5 details; it ended with an AI-style refusal). Neither gave away anything unsafe. The default 120b model has not been tried here yet.
- **Known limits:** the console's lesson test repeats the officer's words exactly, so it checks the wording and not the real model. In 3 tries the real model (`openai/gpt-oss-20b`) followed both lessons with example wording, but not the one with only a reason.

### Merged app on Groq, and the model-limit fix (26 Dec 2026)
- **Live run on `main` after the merges** (Postgres, Redis, agent, Module 3, console; `openai/gpt-oss-120b`): drafts took 0.6 to 0.8 s, risky requests were flagged, the same UPI ID in two chats gave a `correlation.hit`, and a waiting draft survived an agent restart. `eval` passed 12 of 12.
- **`block_ms` of 2000 confirmed:** on a real, quiet Redis, 5000 raises a timeout in redis-py 8 and 2000 does not.
- **Fix:** when the model was down or over its limit, one waiting message held up every approval, pause and other chat. Now only that message waits: for as long as Groq asks, or else 10 s, 20 s and so on up to 5 minutes. Before the late draft the agent checks the case again, so there is none if the case was paused or an officer already answered.
- **Checked live** with one chat held at a faked limit for 25 s: an approval in another chat went out in 0.1 s, a third chat got its draft, and the held chat got its own when the limit ended.
- **Found, not fixed:** Module 3 does not extract names or places yet, so Case notes keep them as unknown and the agent may ask for a name it was already given.

### Module 3 follow-ups on `integration` (26 Dec 2026)
- **Marked detail repeats are matches:** if an account repeats an invented detail that was sent only to another account, Module 3 publishes a `correlation.hit` with a caveat that it is a lead, not proof. It is not an indicator, because the suspect revealed nothing.
- **Bank accounts:** numbers in groups of four (`1234 5678 9012`), after "acc", and before the word ("123456789012 is my account number") are now found.
- **Default model:** `DRAFTER=ollama` stays the default, so suspect text stays on the computer. Groq is switched on in `.env`, for test conversations.

### Evidence packs, QR codes and scam warnings (26 Dec 2026, branch `updated`)
- **Evidence pack** (`agent/evidence.py`, `/api/dashboard/evidence`): one click makes a ZIP of a conversation with a printable report, the stream records as stored with a hash chain, the original messages and photos, and the facts for the section 63(4) certificate. "Check a pack" says which file or record was changed, removed or added. When a pack is made, the stored originals are compared with the hashes taken on arrival.
- **QR codes** (`connectors/qr.py`): the Telegram bot keeps a photo as received and reads its QR codes. The UPI ID, bank account or link inside is a detail like any other, so a photo without text can match another chat. The officer sees what the code says. The model is only told that a payment QR code was sent, because a code can carry instructions.
- **Scam warnings** (`agent/public_warnings.py`, `/api/dashboard/warnings`): seven scam types and nine tactics have fixed English and Tamil texts. The page suggests a warning for each scam seen, and says when a new tactic appears. An officer edits, approves and downloads a poster. Approval is refused if the text has a payment ID, number, link, or a name or case number the system knows. Nothing is published automatically.
- **Known limits:** the hash that packs are checked against is on the same Redis server as the records. A name the system has not seen in a case is not caught in a warning.

### Public check, training, gang roles and voice notes (26 Dec 2026, branch `updated`)
- **"Is this a scam?"** (`agent/public_check.py`, `/api/check`, `python -m app check`): anyone pastes a message and gets danger, be careful or can't tell, with the reasons and advice in English and Tamil. It uses fixed rules, needs no sign-in, saves nothing and runs apart from the dashboard.
- **Officer training** (`agent/training.py`, `/api/dashboard/training`): an officer chats with the simulated scammer, then sees a score, what was learned and what was left out. Nothing is stored.
- **Gang roles** (`agent/gang_roles.py`, `/api/dashboard/roles`): groups accounts joined by a match nobody rejected, and shows the messages in which each one recruits, collects money or threatens.
- **Voice notes** (`connectors/speech.py`): the recording is kept as received, can be played by the officer and goes into the evidence pack. With `SPEECH=groq` it is also written down, and the agent answers it. If it is not written down, the agent asks them to type it.
- **What the real speech test showed:** Groq's `whisper-large-v3` took about 1 s and got a phone number right, but wrote "quickdeals at okaxis" as "quick deals at Okaxis". That would have become the UPI ID `deals@okaxis`, possibly a stranger's. So only phone and account numbers are taken from speech.
- **Known limits:** the public check missed some freshly written scams in our own tries, so it never says a message is safe. The training scammer's habits are our assumptions.

## Yet to do

### Evidence, QR codes and warnings
- [ ] Send the real Telegram bot a photo of a QR code.
- [ ] Have a Tamil speaker review the warnings in `public_warnings.py`.
- [ ] Have a legal officer check the certificate page and the report.
- [ ] Send the real Telegram bot a voice note in Tamil and check what is written down.
- [ ] Have a Tamil speaker review the wording in `public_check.py`.
- [ ] Add a local speech model, so real recordings never leave the computer.

### Groq (any laptop)
- [x] Run `eval --drafter groq` and tune the prompts from the report.
- [ ] Have a Tamil speaker review the Tamil and Tanglish wording in `prompts.py`.

### Teammate laptop (LLM- and Docker-capable): see "Live system" in the README
- [ ] `cd frontend; npm install; npm run dev` and check the three skeleton pages load data from the backend.
- [ ] `docker compose --profile llm up -d` and confirm `qwen3:8b` pulled.
- [x] Run `pytest -m integration` (Postgres engagement repository; the checkpointer keeps a pending draft across a restart).
- [ ] End-to-end with Qwen3: simulate a Tanglish message. Check the draft is short, in the same language, has no links, and arrives in about 60 s or less. Then approve and check the `msg.outbound.request` entry.
- [ ] Measure the `qwen3:8b` draft time on CPU and GPU. (`qwen3:4b` is out: Ollama's version only thinks and never replies.)
- [ ] From `backend/`, run `python -m app eval --drafter ollama --out eval-qwen3.md` and share the report (Tamil-script replies, no disclosure).

### Simulator and lessons
- [ ] Run `experiment --drafter groq` over a few days; the free limit allows about 10 chats a day per model.
- [ ] Have a Tamil speaker review `sim_scripts.json`.
- [ ] Ask an officer whether the scammer's habits are realistic, and adjust them.

### Marked details: to agree with the team
- [x] A repeated detail also becomes a `correlation.hit` (`same_campaign`, type `marked_detail`), so it shows on the match page. Decided by Navneshwar on 26 Dec 2026; Abi can still object.

### Module 2 next steps (no team day-plan found yet, so this order is a proposal)
- [ ] Tune the five persona prompts on real Tanglish and Tamil scam scripts (needs Qwen3: teammate laptop).
- [ ] Let `eval` run per persona (`--persona`), so each persona's replies are checked.
- [ ] Use the eval report from Qwen3 to tune the persona prompt.
- [ ] Wait up to about 5 s for Module 3's indicators before drafting (deferred; today a reply uses the indicators already received).
- [x] Consume `case.control` (Day 4). The console still moves the engagement state itself; Module 4 will once its API exists.
- [ ] Read `msg.outbound.recorded` to replace the "approved" AI turn with the actually-sent one.
- [ ] Docker image for the conversation service.

### Known gaps (accepted for the prototype)
- The officer ID is typed in by hand and the console has no login. It is reachable only from this computer; Module 4's roles should replace this.
- The agent writes one draft at a time, so approvals wait while a slow local model is writing (up to 3 minutes). With Groq that is under a second.
- The console re-reads entire streams every 2 s.
- The live console can inject simulated messages into the real `msg.inbound` (labelled `simulated: true`). Module 3 should skip those.
- In dev mode the first reply to a message can be drafted before the stand-in extractor's indicators land; they steer the next reply.

## Waiting on the team

- [ ] **Everyone:** agree to the module contracts in [TEAMWORK.md](TEAMWORK.md), including the new `match.decision` topic.
- [ ] **Engagement states:** confirm Module 4's list; Module 1's "Manual" maps to `taken_over`.
- [ ] **CorrelationHit field:** `decision` (Module 3's JSON) vs `state` (Module 3's model). The repo uses `decision`.
- [ ] **OutboundRequest:** Module 2's 8 fields plus `case_ref`, `engagement_id` and `platform` (required, so each connector sends only its own).
- [ ] **New topics:** `draft.pending` (Module 2 → console and Module 4), `draft.decision` (console and Module 4 → Module 2) and `draft.outcome` (Module 2 → console and Module 4).
- [ ] **Indicator `type` names (Module 3):** the slot map assumes `upi_id, upi_link, bank_account, ifsc, crypto_wallet, qr_payload, phone, whatsapp_link, telegram_handle, telegram_link, email, url, domain, person_name, company, agency, officer_id, claimed_location`.
- [x] **Take-over sends (Module 1):** Module 1's guard must allow `origin: human_manual` requests while an engagement is `taken_over`. If it only allows sends when the engagement is `active`, every officer reply during a take-over is refused. `may_send(state, origin)` in `app.schemas` now implements this rule; Modules 1 and 4 call it.
- [x] **`msg.delivery` (Module 1):** `DeliveryReceipt.reason` carries Module 1's guard reason code (e.g. `engagement_paused`).
- [ ] **Messages without text (Modules 1, 2 and 4):** photos are now saved as an `attachment` and named on screen. Voice notes are saved too, and the agent answers them. Stickers show as "No text". Decide whether the agent should still draft a reply to those.
- [ ] **`Attachment.qr` (Modules 1 and 3):** new optional field with the text of each QR code. Details from a code have no `span`, and `source_sha256` is the photo's hash. Vishwak and Abi to confirm.
- [ ] **`NormalizedMessage.not_kept` (Modules 1 and 2):** new optional list with `photo` or `voice` for a file that could not be saved. Vishwak and Giri to confirm.
- [ ] **`Attachment.transcript` and `transcribed_by` (Modules 1 and 3):** new optional fields with what the software heard in a voice note, and which model wrote it. Vishwak and Abi to confirm.
- [ ] **Day 4 contract additions (additive):** `DraftPending.persona` (optional persona id) and the `DraftOutcome` kind `cancelled`.
- [ ] **`case.control` order (Module 4):** update the engagements table *before* publishing the command. On resume, the agent drafts only if the engagement already reads `active`.
- [ ] **`engagements` table:** Module 4 owns it and should replace the provisional `backend/app/models/engagements.sql`.
- [ ] **Missing documents:** share the Module 2 design doc and the team day-plan if they exist.
- [x] **GitHub default branch:** set it to `main` (Settings → General → Default branch).

## Log

| Date | What happened |
|---|---|
| 26 Dec 2026 | Review of PR #12: fixed false alarms and a very slow rule in the public check, evidence packs that left out unreadable records or were too large to check, Telegram messages lost with their file, case numbers allowed in public warnings, and shop QR codes read as a false UPI ID. |
| 26 Dec 2026 | Public scam check, officer training, gang roles and voice notes added on `updated`. 920 backend and 12 dashboard tests pass. |
| 26 Dec 2026 | Evidence packs, QR codes in Telegram photos and scam warnings added on `updated`. 690 backend and 10 dashboard tests pass. |
| 26 Dec 2026 | Merged app tested live with Groq. A model limit or outage now holds up only the messages that need the model. 562 tests pass. |
| 26 Dec 2026 | Module 1 on `module1-telegram`: run with a real Telegram bot on Redis and Postgres, with the stub drafter. Text, Tamil and emoji, a photo, officer approval, a restart, take-over, pause and a late AI reply all behave as `TEAMWORK.md` says. Fixed on the way: a listener that died on one odd update, replies lost to a connect timeout, `/start <code>` read as suspect text, and errors that hid Telegram's reason or showed part of the token. 561 tests pass. |
| 25 Dec 2026 | Module 4 on `module4-shop` (stacked on `module1-telegram`): investigator dashboard with sign-in, match review, Shop C, and the browser agent with its hard stops. Checked end to end in memory with the stub drafter; not yet run on Redis and Postgres. |
| 25 Dec 2026 | Module 1 on `module1-telegram`: Telegram connector and the shared send guard. Tested against a fake Bot API; not yet run with a real bot. |
| 25 Dec 2026 | `TEAMWORK.md` with a contract per module, on `team-contracts`. Added `match.decision`, `OutboundRequest.platform` and `may_send`. 228 tests pass. |
| 25 Dec 2026 | Simulated scammer, officer lessons and behaviour experiments added. 474 tests pass. |
| 25 Dec 2026 | Persona cards, marked details and the repeat alert added. 357 tests pass. |
| 25 Dec 2026 | First real replies from Groq; prompts tuned from 3/8 to 12/12 samples. 313 tests pass. |
| 25 Dec 2026 | Message analysis, question planner and officer alerts added. 283 tests pass. |
| 25 Dec 2026 | Groq drafter added. Postgres and Redis run in Docker on Sudhan's laptop for the first time; integration tests and a live check pass. 234 tests pass. `main` made the default branch on GitHub. |
| 20 Dec 2026 | Day 1 plan written and executed. Contracts, officer console, agent, runner and CLI built. 126 tests pass. Pushed to GitHub as `day1-foundation` and `main`. |
| 21 Dec 2026 | Day 4 on `day4-personas`: personas per engagement and the agent reacting to `case.control`. 217 tests pass. Pushed; `main` = `day4-personas`. |
| 21 Dec 2026 | Repo restructured to the team layout (`backend/app/...`, `frontend/`) on `restructure-layout`. 192 tests pass. Pushed; `main` = `restructure-layout` (`937b826`). |
| 20 Dec 2026 | Day 3 plan written and executed on `day3-takeover`: officer take-over replies, shared history, message budget. 192 tests pass. Pushed to GitHub as `day3-takeover` and `main`. |
| 20 Dec 2026 | Day 2 plan written and executed on `day2-objectives`. Decision outcomes, objectives ledger, send window, case notes, delivery status and the `eval` command added. 178 tests pass. Pushed to GitHub as `day2-objectives` and `main`. |
