# How we work together

Four people, four modules, one repo. The **contract** is the part you can't change alone. Everything else in your folder is yours.

**Today's goal:** one working path through all four modules.

> A suspect messages our Telegram bot. The AI drafts a reply, an officer approves it, and it is sent. The suspect gives a UPI ID. The same UPI ID turns up in our test shop's chat. The dashboard shows the match, and an officer approves it.

The abstract is due on **27 Dec 2026**.

## Who owns what

| Module | Owner | Your folders (all yours) |
|---|---|---|
| 1. Connectors | Vishwak | `backend/app/modules/connectors/`, `backend/tests/modules/connectors/` |
| 2. Agent, plus the match review page | Girisudhan | `backend/app/modules/agent/`, `backend/app/api/matches.py` (new), `frontend/`, `backend/tests/modules/agent/` |
| 3. Profiling | Abi | `backend/app/modules/profiling/`, `backend/app/api/suspects.py`, `backend/tests/modules/profiling/` |
| 4. Browser agent and test shop | Navstricks | `backend/app/modules/browser_agent/`, `test_shops/` (new), `backend/tests/modules/browser_agent/` |

Module 2 takes the match page today because Module 4 has the most left to build.

**Shared files. Tell the group before you change one:** `backend/app/schemas/`, `backend/app/models/`, `backend/app/main.py`, `backend/app/config.py`, `backend/requirements.txt`, `docker-compose.yml`. Girisudhan merges these.

## How the modules talk

Modules never call each other. They read and write Redis streams, using the models in `backend/app/schemas/`.

| Stream | Model | Written by | Read by |
|---|---|---|---|
| `msg.inbound` | `NormalizedMessage` | 1, 4 | 2, 3 |
| `msg.outbound.request` | `OutboundRequest` | 2 | 1, 4 |
| `msg.delivery` | `DeliveryReceipt` | 1, 4 | 2 |
| `platform.capability` (optional today) | `PlatformCapability` | 1, 4 | 2 |
| `indicators.extracted` | `IndicatorsExtracted` | 3 | 2 |
| `correlation.hit` | `CorrelationHit` | 3 | 2 (match page) |
| `match.decision` | `MatchDecision` | 2 (match page) | 3 |
| `case.control` | `CaseControl` | 2 (console) | 2; 1 and 4 if useful |

The `draft.*` streams are internal to Module 2 and the console.

## Rules for everyone

1. **Use the shared models.** Write with `encode(model)` and read with `decode(fields, Model)`, both from `app.schemas`. Don't build the JSON by hand.
2. **Use your own consumer group.** Two modules in the same group steal each other's messages. Use `connector-telegram`, `agent-website` and `profiling`. Module 2 already uses `conversation-agent`.
3. **Expect repeats.** A message can arrive twice, so the same input must produce the same ID and must not be sent or counted twice.
4. **Nothing reaches a suspect without an `OutboundRequest`.** Modules 1 and 4 never write their own replies.
5. **Keep the original text.** Never edit or translate `NormalizedMessage.text`.
6. **Test accounts and our own shops only.** No real suspects, no real shops.
7. **Secrets go in `backend/.env`,** which git ignores. Never commit a bot token.

---

## Contract: Module 1 (Connectors)

**Done today:** a Telegram bot receives a message, sends the approved reply and reports what happened.

**You must**
- Publish each suspect message to `msg.inbound` with `platform="telegram"`, `direction="inbound"`, `author_role="suspect"`.
- Build `message_id` from Telegram's own IDs, so a repeat gets the same ID.
- Keep one stable `conversation_id` per chat: letters, digits and `_ . : -` only, 64 characters at most.
- Fill in `engagement_id` and `case_ref`. **The agent ignores a message without them.** For today, read the engagement ID from `.env` and look up its case.
- Act only on outbound requests where `platform == "telegram"`.
- Check all of these just before sending:
  - `policy_verdict == "send"`
  - `may_send(state, request.origin)`, with the state read fresh from the engagements table
  - `check_outbound_text(request.text).verdict == "send"`
  - this `request_id` has not been sent already
  - the conversation is one the suspect started
- Save a photo as an `attachment`: `ref` to the stored file, its `sha256`, and the text of any QR code in `qr`. Save a voice note the same way, with what the software heard in `transcript` and its model in `transcribed_by`. Never put that in `text`, and never lose the message because a file failed: put `photo` or `voice` in `not_kept` instead.
- Publish a `DeliveryReceipt` for every request you handle: `sent`, `failed` or `rejected_by_guard`, with a `reason` if it was not sent.

**You decide:** the Telegram library, polling or webhook, retries, how you store raw messages and hashes, your adapter design, your file layout.

## Contract: Module 2 (Agent and match page)

**Done today:** Qwen3 is tested on a real laptop, and an officer can approve or reject a match on the dashboard.

**You must**
- Publish an `OutboundRequest` only after an officer approves or types it, with `approved_by` filled in.
- Copy `platform` from the suspect's message into the request (already done).
- Show each `CorrelationHit` with both accounts, the shared value, its strength and its `caveat`.
- Publish a `MatchDecision` when the officer decides. Never rewrite the hit. The newest decision for a `hit_id` wins.
- Update the engagements table **before** you publish `case.control`.

**You decide:** prompts, personas, the model, the agent graph, how the console and dashboard look, your API routes for the page.

## Contract: Module 3 (Profiling)

**Done today:** UPI IDs, phone numbers and links are pulled out of messages, and the same value in two conversations raises a match.

**You must**
- Read every suspect message on `msg.inbound`, whatever the platform. Aim to publish indicators within about 5 seconds.
- Tie every indicator to its message with `source_message_id`, `source_sha256` and `span`. For a detail from a QR code, `source_sha256` is the photo's hash and `span` is empty. The same goes for a voice note, with a detector that starts with `voice.`. Take only phone and account numbers from speech: a misheard UPI ID could be a stranger's.
- Use the type names in `backend/app/schemas/ledger.py` (`upi_id`, `phone`, `url` and so on). The agent does not use names that aren't in that list.
- Put the cleaned-up form in `value_norm`, so `QuickDeals@OKAXIS` and `quickdeals@okaxis` match.
- Set `class` honestly: `observed` (it is in the text), `claim` (the suspect says so) or `inference` (we worked it out).
- Publish a `CorrelationHit` when two **different** conversations share a value. Build `hit_id` from the pair and the value, so a repeat gets the same ID.
- Match simulated messages only with simulated ones.
- Describe matches as leads. Never name a real person as the culprit.

**You decide:** regex or LLM or both, scoring, storage, the wording of caveats, what a profile contains, your `/api/suspects` routes. `devextract.py` is a stand-in you can copy from. Keep it, because `python -m app dev` uses it.

## Contract: Module 4 (Browser agent and test shop)

**Done today:** the browser opens our Shop C, holds a chat through it, and stops when it should.

To the rest of the system you are one more connector, so Module 1's contract applies to you with `platform="website"`. On top of that:

**You must**
- Open only the approved shop address. Block every other domain.
- Check for a CAPTCHA, login or payment step **before every action**, in plain code and not by asking the LLM. If you find one, stop and take a screenshot.
- Report a stop as a `DeliveryReceipt` with status `failed` and reason `captcha`, `login_required`, `payment_step` or `off_scope`.
- Make Shop C's chat speak first (for example "Hi, how can I help?"). The agent only replies to messages, so it never starts a chat.
- Show a "TEST SITE" banner on the shop, and add `noindex`.

**You decide:** how you find the chat box, browser-use or plain Playwright, the shop's design and stack, what evidence you capture and where, your file layout.

---

## Building without waiting for each other

Run these from `backend/`, with Redis and Postgres up. Setup is in the [README](README.md). Python 3.12 also works.

- **Run your module as its own process.** Add a `__main__.py` to your folder and start it with `python -m app.modules.<yours>`. Then nobody edits the shared CLI.
- **Keep your settings in your own folder.** Make a small `BaseSettings` class there, as `config.py` does, instead of editing `config.py`.
- **Reuse the stream reader.** `Runner` in `app/modules/agent/runner.py` handles groups, acks and bad messages. Pass it your group name with `settings.model_copy(update={"consumer_group": "profiling"})`.
- **Fake the other modules.** `backend/tests/factories.py` builds ready-made messages, drafts and indicators, and `fakeredis` replaces Redis in tests.
- **Give test files unique names,** such as `test_telegram_guard.py`. Two files with the same name in different folders break pytest here.

## Git

1. Branch from `main`: `module1-telegram`, `module2-matches`, `module3-extraction`, `module4-shop`.
2. Commit small, and pull `main` often.
3. Run `python -m pytest` from `backend/` before you push.
4. Open a PR into `main`. One teammate reads it, then it is merged. Nobody pushes straight to `main`.
5. Merge order today: **3, 1, 2, 4**. If yours is ready early, don't wait.

## Changing the contract

1. Post what you need and why in the group.
2. Make a small PR with only that change and its test.
3. Everyone affected says OK before it merges.

Adding an optional field is usually fine. Renaming or removing a field breaks someone.

## If we run out of time

- **Module 4 is late:** show the match between two Telegram chats.
- **Qwen3 is too slow:** try `LLM_MODEL=qwen2.5-coder:3b`, or Groq for test conversations. Ollama's `qwen3:4b` does not work here (see the README). `DRAFTER=stub` is only for testing the plumbing, and we say so if we show it.

**Not today:** WhatsApp, Messenger, Instagram, X, Shops A and B, OCR, written profiles, login roles, report export.
