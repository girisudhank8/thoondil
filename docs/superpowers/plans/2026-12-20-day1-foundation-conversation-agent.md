# Thoondil Day 1: Foundation, Officer Console and Conversation-Agent Skeleton Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the shared `contracts` package, the officer console (Module 2's front end) and a conversation agent that turns `msg.inbound` into a reply draft. Nothing reaches `msg.outbound.request` until an officer approves the draft in the console. Everything except running the LLM must work on a low-spec laptop.

**Architecture:** This is a monorepo. `contracts/` is a plain Pydantic v2 package that every module installs. The conversation service holds three parts:
- a small FastAPI app that serves a static HTML/JS officer console (no Node build);
- a synchronous LangGraph graph, one thread per `conversation_id`, that stops at an `interrupt()` before it publishes anything;
- a Redis Streams runner.

The drafter is swappable: `StubDrafter` (canned replies, no model) is used on this laptop and `OllamaDrafter` (Qwen3 8B) on teammates' machines. A `dev` command runs the console, the runner and the stub in one process over in-memory Redis, so the whole approval flow works here without Docker.

**Tech Stack:** Python 3.11, Pydantic v2, pydantic-settings, python-ulid, FastAPI and Uvicorn, LangGraph 1.x, langgraph-checkpoint-postgres, psycopg 3, redis-py 5, fakeredis (tests and dev mode), ollama-python, pytest. Infrastructure is in Docker Compose: PostgreSQL 16, Redis 7 and Ollama (`qwen3:8b`, `llm` profile).

**Spec:** The user's Day 1 request and the user's follow-up ("on this machine build only what doesn't need heavy processing, starting with the front end; leave the heavy parts, like running Qwen3 through Ollama, for teammates' laptops"). Also the team docs in the parent folder: `../Module 1 Platform Connectors — research, design and workflow.pdf`, `../Module 3 Extraction, correlation and profiling.pdf` and `../Module 4 Research E-commerce Browser Agent & Investigator Dashboard.docx`. No Module 2 design doc or team day-plan was found.

## Global Constraints

- **Where each part runs.** On this laptop (Intel UHD graphics, 16 GB RAM, no Docker running), no LLM runs, Docker is not required, and every test outside the `integration` marker passes with Docker off. Ollama lives in the Compose profile `llm`. Anything that needs Ollama or Docker is in the teammate checklist (README).
- Python 3.11 (`requires-python = ">=3.11,<3.12"`), Pydantic v2.
- PostgreSQL 16, Redis 7 Streams. Ollama runs locally with model `qwen3:8b`. No case data leaves the machine (condition D9).
- Container ports and the console are bound to `127.0.0.1` only.
- The AI may draft and send only while the engagement is `active` (Module 4).
- Every `OutboundRequest` with `policy_verdict == "send"` carries a non-empty `approved_by` (Module 1 send-guard check 3).
- Outbound text is text only: no links, no files (Module 1 send-guard check 4). The rule lives in `contracts` so Module 1's guard can reuse it.
- Field names follow NormalizedMessage v1: `case_ref`, `engagement_id`, `conversation_id`, `direction` ∈ {`inbound`,`outbound`}, `author_role` ∈ {`suspect`,`ai`,`investigator`,`system`}.
- The wire format is JSON serialised by alias, so the keys `schema`, `class`, `pass` and `bytes` appear as written in the docs. Timestamps are timezone-aware ISO-8601; naive datetimes are rejected.
- Every payload carries `schema: "<name>/<major>"`. Consumers ignore unknown extra fields and reject a different `schema` value.
- IDs are `<prefix>_<ULID>` (`msg`, `req`, `drf`, `cmd`, `ind`, `hit`). SHA-256 values are 64 lowercase hex characters.
- Redis stream entries have exactly one field, `payload`, which holds the JSON string.
- Honest labelling: the console shows a SIMULATED badge on simulated messages, a STUB badge on drafts from `StubDrafter`, and a DEV banner in dev mode (conditions D1/D10).
- The console renders all message and draft text with `textContent` and never with `innerHTML`, because suspect text is hostile input.

## Decisions taken where the docs disagree (raise these at the team sync)

1. **Engagement states:** Module 4's list is used: `draft, pending_approval, active, paused, taken_over, completed, terminated`. Module 1's "Manual" state is treated as `taken_over`.
2. **LinkHit decision field:** Module 3's JSON example uses `decision` and its Pydantic model uses `state`. This plan uses `decision`.
3. **OutboundRequest:** Module 2's 8 fields, plus `case_ref` and `engagement_id` for Module 1's guard check 2.
4. **New topics:** `draft.pending` (Module 2 → console and Module 4) and `draft.decision` (console or Module 4 → Module 2).
5. **`engagements` table:** Module 4 owns it. `infra/postgres/init.sql` creates a provisional copy with Module 4's columns, with `case_id` renamed to `case_ref`.
6. **Console scope:** Module 2's officer console covers only conversations, drafts and engagement pause and resume. Module 4's dashboard can call the same `/api` or replace the console later.

## Review Focus

1. **A message is delivered twice.** The officer gets exactly one draft, and a pending draft is not thrown away. *Task 8, `test_duplicate_inbound_keeps_pending_draft`.*
2. **A new suspect message arrives while a draft is pending.** The old draft is superseded. The console stops offering it, and a late decision on it sends nothing. *Task 6, `test_decision_on_superseded_draft_conflicts`; Task 8, `test_new_inbound_supersedes_pending_draft`.*
3. **The officer approves after the engagement was paused.** Nothing is sent. *Task 8, `test_approve_after_pause_sends_nothing`.*
4. **Suspect text contains HTML or script.** It is shown literally and never executed. *Task 6, `test_static_js_never_uses_innerHTML`, plus the browser check in Task 6 Step 6.*
5. **The drafter fails (Ollama down on a teammate laptop).** The message stays un-acked, no draft is published, and the runner backs off. *Task 9, `test_drafter_failure_leaves_message_pending`.*
6. **A malformed payload, or one with a newer schema, arrives on a stream.** It is dead-lettered and acked, the loop does not crash, and the console skips the entry. *Task 5, `test_decode_ignores_unknown_fields`; Task 6, `test_undecodable_entries_are_skipped`; Task 9, `test_poison_entry_goes_to_deadletter`.*

---

## File Structure

```
thoondil/
  .gitignore  .env.example  README.md  docker-compose.yml  .claude/launch.json
  infra/postgres/init.sql
  contracts/                          # dist "thoondil-contracts", import thoondil_contracts
    pyproject.toml
    src/thoondil_contracts/
      __init__.py _base.py ids.py hashing.py engagement.py control.py
      messages.py outbound.py content_rules.py drafts.py
      indicators.py correlation.py topics.py bus.py
    tests/ (+ fixtures/*.json)
  services/conversation/              # dist "thoondil-conversation", import thoondil_conversation
    pyproject.toml
    src/thoondil_conversation/
      engagements.py   # EngagementRow, EngagementRepo, in-memory + Postgres repos
      web/
        streams.py     # read_topic, entry_key, classify_drafts, transcript, conversations
        app.py         # create_app, create_dev_app
        static/        # index.html, app.js, styles.css
      config.py prompts.py drafter.py   # Settings, persona, StubDrafter, OllamaDrafter
      ports.py         # Publisher, RedisPublisher, RecordingPublisher
      graph.py         # LangGraph graph + handle_inbound / handle_decision
      runner.py cli.py __main__.py
    tests/
```

---

### Task 1: Repository and Docker Compose infrastructure (written here, run by teammates)

**Files:** Create `.gitignore`, `.env.example`, `docker-compose.yml`, `infra/postgres/init.sql`, `README.md`.

**Interfaces:**
- Produces: `postgres` on `127.0.0.1:5432` (db, user `thoondil`), `redis` on `127.0.0.1:6379`, and `ollama` on `127.0.0.1:11434` under `profiles: ["llm"]`. The `engagements` table has `id text pk, case_ref text not null, target text, platform text, objective text, scope_json jsonb not null default '{}', state text not null check (state in the 7 states), approved_by text, updated_at timestamptz not null default now()`.
- `.env.example`: `POSTGRES_PASSWORD=change-me`, `DATABASE_URL=postgresql://thoondil:change-me@localhost:5432/thoondil`, `REDIS_URL=redis://localhost:6379/0`, `OLLAMA_BASE_URL=http://localhost:11434`, `LLM_MODEL=qwen3:8b`, `DRAFTER=ollama`.

- [ ] **Step 1:** Run `git init`. `.gitignore` covers `.venv/`, `__pycache__/`, `.env`, `*.egg-info/` and `.pytest_cache/`.
- [ ] **Step 2: Write `docker-compose.yml`:**
  - `postgres:16-alpine` (healthcheck `pg_isready -U thoondil`, `init.sql` mounted into `/docker-entrypoint-initdb.d/`).
  - `redis:7-alpine` (`redis-server --appendonly yes`, healthcheck `redis-cli ping`).
  - `ollama/ollama` and a one-shot `ollama-pull` (`entrypoint: ["ollama","pull","${LLM_MODEL:-qwen3:8b}"]`, `OLLAMA_HOST=http://ollama:11434`, `depends_on: ollama: service_healthy`, `restart: "no"`). Both carry `profiles: ["llm"]`.
  - Named volumes for each service.
- [ ] **Step 3: Write `README.md`:**
  - **"Light laptop (no Docker, no LLM)":** create the venv, install, then `python -m thoondil_conversation dev` and open <http://127.0.0.1:8765>.
  - **"Teammate laptop (LLM-capable)":** `docker compose --profile llm up -d`; set `DRAFTER=ollama` in `.env`; run `pytest -m integration`; then the real-model smoke (Task 9 Step 7). Notes: give Docker Desktop at least 8 GB, and stop native Ollama because of the port-11434 conflict.
- [ ] **Step 4:** Run `docker compose config -q`, then `docker compose --profile llm config -q`. Both parse without the daemon. Expected: exit 0, no output.
- [ ] **Step 5:** Commit `chore: docker compose infra (postgres, redis, ollama in llm profile)`.

---

### Task 2: Contracts package skeleton: base model, IDs, SHA-256 helper

**Files:** Create `contracts/pyproject.toml`, `contracts/src/thoondil_contracts/{__init__,_base,ids,hashing}.py`. Test `contracts/tests/test_hashing.py` and `test_ids.py`.

**Interfaces:**
- `class ContractError(ValueError)`. `Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]`.
- `class WireModel(BaseModel)` with `model_config = ConfigDict(populate_by_name=True, extra="ignore", frozen=True)`, `to_wire(self) -> str` (JSON, `by_alias=True`) and `@classmethod from_wire(cls, data: str | bytes) -> Self`.
- `new_id(prefix: str) -> str` returns `f"{prefix}_{ULID()}"`. A prefix that does not match `^[a-z]{2,8}$` raises `ValueError`.
- `GENESIS_HASH = "0" * 64`. `sha256_hex(data: bytes | str) -> str` (UTF-8 for str). `sha256_file(path, chunk_size: int = 1 << 20) -> str`.
- `canonical_sha256(obj: BaseModel | Mapping[str, Any]) -> str`: models are dumped `mode="json", by_alias=True`, then `json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)` is UTF-8 encoded and hashed.
- `chain_link(prev_hash: str, record_hash: str) -> str` returns `sha256_hex(prev_hash + record_hash)`. Raises `ValueError` unless both are 64 lowercase hex characters.
- `pyproject.toml`: setuptools src layout, deps `pydantic>=2.7`, `python-ulid>=2.7`. Extra `dev = ["pytest>=8"]`.

- [ ] **Step 1: Write failing tests:**

```python
def test_known_vectors():
    assert sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert sha256_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"

def test_str_is_utf8():
    assert sha256_hex("வணக்கம்") == sha256_hex("வணக்கம்".encode("utf-8"))

def test_file_matches_bytes(tmp_path):
    p = tmp_path / "f.bin"; p.write_bytes(b"x" * 3_000_000)
    assert sha256_file(p, chunk_size=1024) == sha256_hex(b"x" * 3_000_000)

def test_canonical_is_key_order_independent():
    assert canonical_sha256({"b": 1, "a": "த"}) == canonical_sha256({"a": "த", "b": 1})

def test_chain_link():
    r = sha256_hex("record")
    assert chain_link(GENESIS_HASH, r) == sha256_hex(GENESIS_HASH + r)
    with pytest.raises(ValueError): chain_link("abc", r)
    with pytest.raises(ValueError): chain_link(GENESIS_HASH, r.upper())

def test_new_id_format_and_uniqueness():
    ids = {new_id("drf") for _ in range(1000)}
    assert len(ids) == 1000
    assert all(re.fullmatch(r"drf_[0-9A-HJKMNP-TV-Z]{26}", i) for i in ids)
    with pytest.raises(ValueError): new_id("Bad-Prefix")
```

- [ ] **Step 2:** Run `py -3.11 -m venv .venv`, then `pip install -e contracts[dev]`, then `pytest contracts -v`. Expected: FAIL (ImportError).
- [ ] **Step 3:** Implement `_base.py`, `ids.py`, `hashing.py` and the `__init__` re-exports.
- [ ] **Step 4:** Run `pytest contracts -v`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(contracts): base wire model, ids, sha256 helpers`.

---

### Task 3: Engagement state list and control commands

**Files:** Create `contracts/src/thoondil_contracts/{engagement,control}.py`. Test `contracts/tests/test_engagement.py` and `test_control.py`.

**Interfaces:**
- `class EngagementState(StrEnum)`: `DRAFT="draft", PENDING_APPROVAL="pending_approval", ACTIVE="active", PAUSED="paused", TAKEN_OVER="taken_over", COMPLETED="completed", TERMINATED="terminated"`. `TERMINAL_STATES = frozenset({COMPLETED, TERMINATED})`.
- `TRANSITIONS: Mapping[EngagementState, frozenset[EngagementState]]`, exactly:
  - draft → {pending_approval, terminated}
  - pending_approval → {active, draft, terminated}
  - active → {paused, taken_over, completed, terminated}
  - paused → {active, taken_over, completed, terminated}
  - taken_over → {active, paused, completed, terminated}
  - completed, terminated → {}
- `class InvalidTransition(ValueError)`. `transition(current, target) -> EngagementState`. `ai_may_send(state) -> bool` is `True` only for `ACTIVE`.
- `class ControlCommand(StrEnum)`: `PAUSE="pause", RESUME="resume", TAKEOVER="takeover", TERMINATE="terminate"`.
- `class CaseControl(WireModel)`: `schema_: Literal["case_control/1"] = Field("case_control/1", alias="schema")`, `command_id`, `case_ref`, `engagement_id`, `command: ControlCommand`, `issued_by: str`, `issued_at: AwareDatetime`, `reason: str | None = None`.
- `COMMAND_TARGET = {PAUSE: PAUSED, RESUME: ACTIVE, TAKEOVER: TAKEN_OVER, TERMINATE: TERMINATED}`.
- `apply_command(current, command) -> EngagementState` validates via `transition`.
- `allowed_commands(current) -> list[ControlCommand]`: the commands whose target is in `TRANSITIONS[current]`, in enum order.

- [ ] **Step 1: Write failing tests:**
  - `test_only_active_may_send` (all 7 states).
  - `test_terminal_states_have_no_exits`.
  - `test_resume_from_taken_over`.
  - `test_pause_from_completed_raises`.
  - `test_terminate_from_every_non_terminal_state`.
  - `test_allowed_commands_for_active` (== `[PAUSE, TAKEOVER, TERMINATE]`).
  - `test_allowed_commands_for_terminated_empty`.
  - `test_case_control_wire_roundtrip` (`"schema"` key; `from_wire(to_wire()) == cc`).
  - `test_case_control_rejects_naive_datetime`.
- [ ] **Step 2:** Run `pytest contracts -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement both modules.
- [ ] **Step 4:** Run `pytest contracts -v`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(contracts): engagement states and case control`.

---

### Task 4: NormalizedMessage, OutboundRequest, content rule, draft messages

**Files:** Create `contracts/src/thoondil_contracts/{messages,outbound,content_rules,drafts}.py` and `contracts/tests/fixtures/normalized_message_v1.json`. Test `contracts/tests/test_messages.py`, `test_outbound.py`, `test_content_rules.py` and `test_drafts.py`.

**Interfaces:**
- `Direction = Literal["inbound","outbound"]`, `AuthorRole = Literal["suspect","ai","investigator","system"]`, `Origin = Literal["ai_approved","human_manual"]`, `PolicyVerdict = Literal["send","hold","block"]` (all in `messages.py`, re-exported).
- `Sender(WireModel)`: `platform_user_id: str`, `handle: str | None = None`, `display_name: str | None = None`.
- `Attachment(WireModel)`: `type`, `mime`, `size: int = Field(alias="bytes", ge=0)`, `ref`, `sha256: Sha256Hex`.
- `NormalizedMessage(WireModel)`: `schema_: Literal["normalized_message/1"]` (alias `schema`, default set), `message_id`, `case_ref: str | None`, `engagement_id: str | None`, `conversation_id`, `platform`, `channel: str | None`, `account_id`, `platform_conversation_id: str | None`, `direction: Direction`, `author_role: AuthorRole`, `origin: Origin | None = None`, `sender: Sender`, `platform_message_id: str | None`, `reply_to_platform_message_id: str | None = None`, `sent_at: AwareDatetime | None`, `received_at: AwareDatetime`, `text: str = ""`, `links: list[str] = []`, `attachments: list[Attachment] = []`, `raw_ref: str | None`, `raw_sha256: Sha256Hex | None`, `chain_seq: int | None`, `simulated: bool = False`. The nullable fields without an explicit default default to `None`.
- `OutboundRequest(WireModel)`: `schema_: Literal["outbound_request/1"]`, `request_id`, `case_ref`, `engagement_id`, `conversation_id`, `text`, `not_before: AwareDatetime`, `origin: Origin`, `decision_trace_id: str | None`, `approved_by: str | None`, `policy_verdict: PolicyVerdict`. A validator rejects `send` without a non-blank `approved_by`.
- `content_rules.py`:
  - `@dataclass(frozen=True) class ContentCheck: verdict: PolicyVerdict; reasons: tuple[str, ...]`
  - `LINK_RE` (exact): `(?i)\b(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|in|net|org|io|me|xyz|app|test|link|info|co)\b(?:/\S*)?`
  - `check_outbound_text(text: str, max_chars: int = 1000) -> ContentCheck` collects the reasons `"empty"` (blank after strip), `"contains_link"` and `"too_long"`, in that order. Any reason → `block`, otherwise `send`.
- `DraftPending(WireModel)`: `schema_: Literal["draft_pending/1"]`, `draft_id`, `case_ref`, `engagement_id`, `conversation_id`, `in_reply_to_message_id`, `text`, `text_sha256: Sha256Hex`, `policy_verdict: PolicyVerdict`, `policy_reasons: list[str] = []`, `model: str`, `created_at: AwareDatetime`. A validator requires `text_sha256 == sha256_hex(text)`.
- `DraftAction = Literal["approve","edit","reject"]`.
- `DraftDecision(WireModel)`: `schema_: Literal["draft_decision/1"]`, `draft_id`, `conversation_id`, `action: DraftAction`, `officer_id: str = Field(min_length=1)`, `edited_text: str | None = None`, `reason: str | None = None`, `decided_at: AwareDatetime`. `edit` requires non-blank `edited_text`; otherwise `edited_text` must be `None`.

- [ ] **Step 1:** Copy Module 1's NormalizedMessage v1 example into the fixture verbatim, with real 64-hex values for the two `"..."` hashes.
- [ ] **Step 2: Write failing tests:**
  - `test_doc_example_parses` (`attachments[0].size == 84211`; the text contains "pannunga").
  - `test_wire_uses_doc_keys` (`schema` and `bytes` present; no `schema_` or `size`).
  - `test_unassigned_message_allowed`.
  - `test_bad_sha_rejected`.
  - `test_send_requires_approver` (None and "  " raise; `hold` without an approver is OK).
  - `test_content_allows_plain_tanglish` ("Sari sis, eppadi pay pannanum?").
  - `test_content_allows_numbers_and_ellipsis` ("ok... 150 rs, 3.5 hours?").
  - `test_content_blocks_links`, parametrized over `https://x.com/a`, `www.abc.in`, `wa.me/919800000000`, `t.me/joinchat` and `quickdeals.test/pay`.
  - `test_content_blocks_empty_and_too_long`.
  - `test_draft_hash_must_match_text`.
  - `test_edit_requires_text`, `test_approve_forbids_edited_text` and `test_decision_requires_officer`.
- [ ] **Step 3:** Run `pytest contracts -v`. Expected: the new tests FAIL.
- [ ] **Step 4:** Implement the four modules.
- [ ] **Step 5:** Run `pytest contracts -v`. Expected: all PASS.
- [ ] **Step 6:** Commit `feat(contracts): NormalizedMessage v1, OutboundRequest, content rule, drafts`.

---

### Task 5: Indicators, correlation hits, topics and the stream envelope

**Files:** Create `contracts/src/thoondil_contracts/{indicators,correlation,topics,bus}.py` and `contracts/tests/fixtures/{indicator_v1,correlation_hit_v1}.json`. Test `contracts/tests/test_indicators.py`, `test_correlation.py` and `test_bus.py`.

**Interfaces:**
- `IndicatorClass = Literal["observed","claim","inference"]`, `ExtractionPass = Literal["detectors","llm"]`.
- `DerivedIndicator(WireModel)`: `type`, `value`, `cls: IndicatorClass = Field(alias="class")`.
- `Indicator(WireModel)`: `indicator_id`, `case_ref`, `conversation_id`, `source_message_id`, `source_sha256: Sha256Hex`, `type`, `value`, `value_norm`, `cls` (alias `class`), `span: tuple[int, int] | None = None`, `detector`, `valid_format: bool`, `confidence: float = Field(ge=0, le=1)`, `derived: list[DerivedIndicator] = []`, `pass_: ExtractionPass` (alias `pass`), `source_grade: str | None = None`, `info_grade: int | None = None`.
- `IndicatorsExtracted(WireModel)`: `schema_: Literal["indicators_extracted/1"]`, `message_id`, `case_ref`, `conversation_id`, `pass_` (alias `pass`), `indicators: list[Indicator]`.
- `Endpoint(WireModel)`: `conversation_id`, `account`. `SharedItem(WireModel)`: `type`, `value`, `indicator_ids: list[str]`, `specificity: float`.
- `CorrelationHit(WireModel)`: `schema_: Literal["correlation_hit/1"]`, `hit_id`, `case_ref`, `a: Endpoint`, `b: Endpoint`, `strength: Literal["exact","weak"]`, `meaning: Literal["same_channel","same_payee","same_service","same_campaign"]`, `shared: list[SharedItem]`, `score: float`, `caveat: str`, `decision: Literal["pending","approved","rejected"] = "pending"`.
- `topics.py`: `MSG_INBOUND="msg.inbound"`, `MSG_OUTBOUND_REQUEST="msg.outbound.request"`, `MSG_OUTBOUND_RECORDED="msg.outbound.recorded"`, `MSG_DELIVERY="msg.delivery"`, `PLATFORM_CAPABILITY="platform.capability"`, `CASE_CONTROL="case.control"`, `INDICATORS_EXTRACTED="indicators.extracted"`, `CORRELATION_HIT="correlation.hit"`, `DRAFT_PENDING="draft.pending"`, `DRAFT_DECISION="draft.decision"`, `AUDIT_EVENT="audit.event"`. `TOPIC_MODEL: Mapping[str, type[WireModel]]` maps inbound, outbound request, outbound recorded (→ NormalizedMessage), case control, indicators, correlation and both draft topics.
- `bus.py`: `PAYLOAD_FIELD = "payload"`. `encode(model) -> dict[str, str]`. `decode(fields: Mapping[str | bytes, str | bytes], model: type[T]) -> T` accepts str or bytes and raises `ContractError` (cause chained) on a missing field, bad JSON or a validation failure.

- [ ] **Step 1:** Write the fixtures from Module 3's Indicator and LinkHit examples, with real hashes and the `decision` key.
- [ ] **Step 2: Write failing tests:**
  - `test_indicator_doc_example_parses`, `test_indicator_wire_keys` and `test_confidence_bounds`.
  - `test_hit_doc_example_parses`.
  - `test_encode_decode_roundtrip`, `test_decode_accepts_bytes` and `test_decode_ignores_unknown_fields`.
  - `test_decode_rejects_other_schema_version` (`normalized_message/2`).
  - `test_decode_missing_payload_raises` and `test_decode_bad_json_raises`.
  - `test_topic_model_covers_draft_topics`.
- [ ] **Step 3:** Run `pytest contracts -v`. Expected: the new tests FAIL.
- [ ] **Step 4:** Implement the modules and extend the `__init__` re-exports.
- [ ] **Step 5:** Run `pytest contracts -v`. Expected: all PASS.
- [ ] **Step 6:** Commit `feat(contracts): indicators, correlation hits, topics, stream envelope`.

---

### Task 6: Officer console (front end), with its API and engagement repository

**Files:**
- Create: `services/conversation/pyproject.toml`, `src/thoondil_conversation/{__init__,engagements}.py`, `src/thoondil_conversation/web/{__init__,streams,app}.py`, `src/thoondil_conversation/web/static/{index.html,app.js,styles.css}` and `.claude/launch.json`.
- Test: `services/conversation/tests/test_streams.py`, `tests/test_console_api.py` and `tests/test_engagements.py`.

**Interfaces:**
- Consumes: Tasks 3–5 (`EngagementState`, `transition`, `apply_command`, `allowed_commands`, `CaseControl`, `NormalizedMessage`, `OutboundRequest`, `DraftPending`, `DraftDecision`, `check_outbound_text`, `encode`/`decode`, topics, `new_id`).
- `engagements.py`:
  - `@dataclass(frozen=True) class EngagementRow: id: str; case_ref: str; state: EngagementState; target: str | None = None; platform: str | None = None`
  - `class EngagementRepo(Protocol)`: `get_state(id) -> EngagementState | None`, `get(id) -> EngagementRow | None`, `list_all() -> list[EngagementRow]`, `set_state(id, new: EngagementState) -> EngagementRow` (validates via `transition`; `KeyError` if unknown), and `upsert(row) -> None` (seeding, no transition check).
  - `InMemoryEngagementRepo(rows: Iterable[EngagementRow] = ())`.
  - `PostgresEngagementRepo(conninfo: str)` (psycopg, sync). `set_state` runs `UPDATE … SET state=%s, updated_at=now() WHERE id=%s AND state=%s` and raises `InvalidTransition` if 0 rows change (a concurrent change).
- `web/streams.py`:
  - `entry_key(entry_id: str) -> tuple[int, int]` splits `"ms-seq"` and compares numerically, never as strings.
  - `read_topic(r, topic, model: type[T]) -> list[tuple[str, T]]` runs `XRANGE - +` and skips (and logs) entries that raise `ContractError`.
  - `DraftStatus = Literal["pending","decided","superseded"]`.
  - `classify_drafts(drafts: list[tuple[str, DraftPending]], decisions: list[DraftDecision], inbound: list[tuple[str, NormalizedMessage]]) -> dict[str, DraftStatus]`. A draft is `decided` if any decision names it. It is `superseded` if a later draft entry exists for the same conversation, or a later inbound suspect entry exists for that conversation. Otherwise it is `pending`.
  - `class TranscriptItem(BaseModel)`: `kind: Literal["suspect","ai"]`, `message_id: str`, `text: str`, `at: datetime`, `simulated: bool = False`, `approved_by: str | None = None`.
  - `transcript(conversation_id, inbound, outbound: list[tuple[str, OutboundRequest]]) -> list[TranscriptItem]` merges both lists in `entry_key` order.
  - `class ConversationSummary(BaseModel)`: `conversation_id`, `engagement_id: str | None`, `case_ref: str | None`, `last_text: str`, `last_at: datetime`, `pending_draft_id: str | None`.
  - `conversations(inbound, statuses: dict[str, DraftStatus], drafts) -> list[ConversationSummary]`, newest first.
- `web/app.py`: `create_app(r: redis.Redis, repo: EngagementRepo, *, meta: dict[str, str], clock: Callable[[], datetime] = utcnow) -> FastAPI`. Routes:
  - `GET /api/meta` → `meta` (e.g. `{"mode": "dev", "drafter": "stub"}`).
  - `GET /api/engagements` → `[{id, case_ref, state, target, platform, allowed_commands}]`.
  - `POST /api/engagements/{id}/control` with body `ControlIn{command: ControlCommand, officer_id: str (min 1), reason: str | None}`. Unknown id → 404. `InvalidTransition` → 409. Otherwise it calls `set_state`, XADDs a `CaseControl` to `case.control`, and returns 200 with the row.
  - `GET /api/conversations` → `list[ConversationSummary]`. `GET /api/conversations/{cid}/transcript` → `list[TranscriptItem]`.
  - `GET /api/drafts/pending` → `list[DraftPending]` (wire JSON).
  - `POST /api/drafts/{draft_id}/decision` with body `DecisionIn{action, officer_id (min 1), edited_text: str | None, reason: str | None}`:
    - Unknown → 404. `decided` or `superseded` → 409 `{"detail": "<status>"}`.
    - For `edit`, a `check_outbound_text` block → 422 `{"detail": {"reasons": [...]}}`.
    - An invalid `DraftDecision` → 422.
    - Otherwise XADD to `draft.decision` → 202 `{"draft_id", "action"}`.
  - `POST /api/simulate/inbound` with body `SimulateIn{conversation_id: str (pattern ^[A-Za-z0-9_.:-]{1,64}$), engagement_id: str, text: str (1..2000)}`. Unknown engagement → 404. Otherwise it XADDs a NormalizedMessage to `msg.inbound` (`message_id=new_id("msg")`, `case_ref` from the repo, `platform="simulator"`, `account_id="acct_sim"`, `direction="inbound"`, `author_role="suspect"`, `sender.platform_user_id=conversation_id`, `received_at=sent_at=clock()`, `simulated=True`) → 202 `{"message_id"}`.
  - Static files are mounted at `/` (`html=True`) after the API routes.
  - `create_dev_app(seed_demo: bool = True) -> FastAPI`:
    - uses `fakeredis.FakeRedis(decode_responses=True)` and `InMemoryEngagementRepo([EngagementRow("eng_demo", "TNCCPS/2026/DEMO", ACTIVE, target="demo suspect", platform="simulator")])`;
    - sets `meta={"mode": "dev", "drafter": "stub"}`;
    - exposes `app.state.redis` and `app.state.repo` for Task 9;
    - when `seed_demo` is set, writes one simulated inbound and one `DraftPending` (`model="stub"`) for `conv_demo_1`.
- **Static UI:**
  - **Layout:** a header (title "Thoondil · Conversation console", officer-ID input persisted in `localStorage["thoondil.officer"]`, a DEV banner when `meta.mode == "dev"`) and three columns.
  - **Left column:** engagements, each with a state pill and one button per `allowed_commands`; below them, conversations with a dot when a draft is pending.
  - **Centre column:** the transcript (suspect on the left, AI on the right, a SIMULATED badge) and a simulator form ("Send as suspect (simulated)": engagement select, conversation ID with a "new" option, text).
  - **Right column:** the selected conversation's pending draft in an editable textarea, with the policy verdict and reasons, a model badge (STUB in amber), and two buttons. **Approve** becomes **Approve edited** (`action: "edit"`) when the text has changed. **Reject** has an optional reason. A 409 or 422 response is shown inline.
  - **Behaviour:** polls every 2 s. Decision and control buttons stay disabled until an officer ID is entered.
  - **Fonts:** `system-ui, "Nirmala UI", "Latha", sans-serif` (Tamil-capable on Windows).
  - **Safety:** all dynamic text goes through `textContent` or `createElement`; there is no `innerHTML` anywhere.
- `pyproject.toml` deps: `thoondil-contracts`, `fastapi>=0.115`, `uvicorn>=0.30`, `redis>=5`, `psycopg[binary]>=3.2`, `fakeredis>=2.23`, `langgraph>=1.0`, `langgraph-checkpoint-postgres>=2.0`, `ollama>=0.5`, `pydantic-settings>=2.3`. Extra `dev = ["pytest>=8", "httpx>=0.27"]`. The pytest marker is `integration`.
- `.claude/launch.json` adds a config `console` that runs `.venv/Scripts/python.exe -m uvicorn --factory thoondil_conversation.web.app:create_dev_app --host 127.0.0.1 --port 8765` on port 8765.

- [ ] **Step 1: Write failing tests** (fakeredis, `TestClient(create_app(...))`, in-memory repo):
  - `test_entry_key_numeric_ordering` (`entry_key("10-1") > entry_key("9-5")`).
  - `test_classify_pending_decided_superseded_by_draft_and_by_inbound`.
  - `test_undecodable_entries_are_skipped`.
  - `test_simulate_inbound_publishes_simulated_message` and `test_simulate_unknown_engagement_404`.
  - `test_pending_lists_latest_undecided_draft`.
  - `test_decision_approve_publishes_draft_decision` (202; the `draft.decision` entry has `officer_id`).
  - `test_decision_twice_conflicts` (second call → 409).
  - `test_decision_on_superseded_draft_conflicts` (both supersession routes → 409).
  - `test_edit_with_link_rejected_422` (reasons include `contains_link`; nothing published) and `test_edit_without_text_422`.
  - `test_unknown_draft_404`.
  - `test_transcript_merges_inbound_and_outbound_in_order`.
  - `test_control_pause_then_resume` (state updated; two `case.control` entries) and `test_control_invalid_transition_409` (terminate, then resume).
  - `test_engagements_list_allowed_commands`.
  - `test_suspect_html_returned_verbatim` (`<img src=x onerror=alert(1)>` round-trips unchanged).
  - `test_static_js_never_uses_innerHTML` (the strings `innerHTML`, `outerHTML` and `insertAdjacentHTML` do not appear in `app.js`).
  - `test_index_served`.
  - `test_in_memory_repo_set_state_validates`.
- [ ] **Step 2:** Run `pip install -e services/conversation[dev]`, then `pytest services/conversation -v`. Expected: FAIL (ImportError).
- [ ] **Step 3:** Implement `engagements.py`, `web/streams.py` and `web/app.py`.
- [ ] **Step 4:** Implement `static/index.html`, `app.js` and `styles.css` to the UI spec above.
- [ ] **Step 5:** Run `pytest services/conversation -v -m "not integration"`. Expected: all PASS.
- [ ] **Step 6: Browser check.** Open the `console` preview.
  1. The DEV banner and the demo conversation with a STUB draft appear.
  2. Entering an officer ID enables the buttons.
  3. Approving removes the draft.
  4. Simulating `<img src=x onerror=alert(1)>` shows it as literal text.
  5. Pausing `eng_demo` changes the pill and the button set.
  6. No console errors.
- [ ] **Step 7:** Commit `feat(conversation): officer console front end and API`.

---

### Task 7: Drafters (stub for this laptop, Ollama for teammates) and settings

**Files:** Create `src/thoondil_conversation/{config,prompts,drafter}.py`. Test `tests/test_drafter.py`.

**Interfaces:**
- `Settings(BaseSettings)` reads the env and `.env`, case-insensitive: `redis_url="redis://localhost:6379/0"`, `database_url="postgresql://thoondil:change-me@localhost:5432/thoondil"`, `ollama_base_url="http://localhost:11434"`, `llm_model="qwen3:8b"`, `drafter: Literal["ollama","stub"] = "ollama"`, `llm_timeout_s: float = 180`, `consumer_group="conversation-agent"`, `consumer_name: str = socket.gethostname()`, `block_ms: int | None = 5000`, `idle_sleep_s: float = 0.5`, `max_draft_chars: int = 1000`, `retry_backoff_s: float = 10`, `console_port: int = 8765`.
- `Turn = TypedDict("Turn", {"role": Literal["suspect","ai","investigator"], "text": str, "message_id": str})`.
- `PERSONA_DEFAULT` (exact copy below). `build_messages(turns, persona) -> list[dict[str, str]]` puts the system message first, maps `suspect → "user"` and `ai`/`investigator → "assistant"`, and keeps the order.
- `class DrafterError(RuntimeError)`. `class Drafter(Protocol): model_name: str; def draft(self, turns: Sequence[Turn]) -> str; def check_ready(self) -> None`.
- `StubDrafter` (`model_name="stub"`) returns `STUB_REPLIES[n % 4]`, where `n` is the number of suspect turns minus 1. `check_ready` is a no-op. `STUB_REPLIES` is exactly: `("Hello, who is this? How did you get my number?", "Sari, what is this job exactly? Enna velai?", "How much do I have to pay first, and to whom?", "Ok wait, let me check with my family and tell you.")`.
- `strip_think(text) -> str` removes `<think>…</think>` blocks, including an unclosed leading one, and strips whitespace.
- `OllamaDrafter(model, base_url, timeout_s, persona=PERSONA_DEFAULT)` uses `ollama.Client(host=base_url, timeout=timeout_s).chat(model=..., messages=..., think=False, options={"temperature": 0.7, "num_predict": 256})` and returns `strip_think(content)`. Any exception, or an empty result, becomes `DrafterError`. `check_ready()` calls `client.show(model)`; on failure it raises `DrafterError("model <m> not available at <url>; run: docker compose --profile llm up -d")`.
- `make_drafter(settings) -> Drafter`.

`PERSONA_DEFAULT` (placeholder; Module 2 will tune it later):

```
You are chatting as an ordinary person in Tamil Nadu who has been contacted by a stranger.
Reply in the same language and script the other person used (Tamil, English or Tanglish).
Keep replies short: one or two sentences, casual, curious and a little cautious.
Ask questions that get them to explain who they are, how the offer works and how payment is made.
Never share real names, addresses, bank, card, UPI or OTP details. Never agree to pay or send money.
Never include links, phone numbers or files. Never threaten, never say you are police or an AI,
and never encourage them to commit any new offence.
Reply with the message text only.
```

- [ ] **Step 1: Write failing tests.** These need no network; Ollama is monkeypatched.
  - `test_stub_cycles_replies` and `test_stub_passes_content_rule` (every reply → `send`).
  - `test_strip_think` (closed block, unclosed block, no block) and `test_build_messages_roles`.
  - `test_ollama_drafter_wraps_errors` (`ConnectionError` → `DrafterError`) and `test_ollama_drafter_rejects_empty`.
  - `test_ollama_drafter_passes_think_false` (`think is False`; `num_predict == 256`).
  - `test_make_drafter_selects_by_setting`.
- [ ] **Step 2:** Run `pytest services/conversation/tests/test_drafter.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `config.py`, `prompts.py` and `drafter.py`.
- [ ] **Step 4:** Run `pytest services/conversation -v -m "not integration"`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(conversation): settings, stub and ollama drafters`.

---

### Task 8: LangGraph conversation graph with an officer-approval interrupt

**Files:** Create `src/thoondil_conversation/{ports,graph}.py`. Test `tests/test_graph.py`.

**Interfaces:**
- `ports.py`:
  - `class Publisher(Protocol): def publish(self, topic: str, model: WireModel) -> str`
  - `RedisPublisher(r)` runs `XADD topic encode(model)`. `RecordingPublisher` keeps `.sent: list[tuple[str, WireModel]]`.
- `graph.py`:
  - `@dataclass class AgentDeps: drafter: Drafter; engagements: EngagementRepo; publisher: Publisher; max_draft_chars: int = 1000; clock: Callable[[], datetime] = utcnow`
  - `class ConversationState(TypedDict, total=False)`: `conversation_id`, `case_ref`, `engagement_id`, `incoming: NormalizedMessage`, `turns: Annotated[list[Turn], merge_turns]`, `pending_draft: DraftPending | None`, `decision: DraftDecision | None`, `outcome: str`
  - `merge_turns(left, right) -> list[Turn]` skips any `message_id` already present.
  - `Outcome = Literal["ignored","ignored_unassigned","duplicate","skipped_inactive","awaiting_approval","sent","rejected","blocked_by_policy","engagement_inactive_at_dispatch","stale_decision"]`
  - `thread_config(conversation_id) -> {"configurable": {"thread_id": conversation_id}}`
  - `build_graph(deps, checkpointer) -> CompiledStateGraph`, `handle_inbound(graph, msg) -> Outcome`, `handle_decision(graph, decision) -> Outcome`

Graph: `START → ingest → gate → (draft → review → dispatch) | END`. The rules:

- **`handle_inbound`**: returns `ignored` unless the message is inbound and from the suspect, and `ignored_unassigned` if `engagement_id` or `case_ref` is `None`. It returns `duplicate` if `msg.message_id` is already in the thread's `turns`. This check is made **before** invoking, because invoking would restart the thread and drop a pending interrupt. Otherwise it invokes and returns `awaiting_approval` when the result contains `__interrupt__`, else `outcome`.
- **`ingest`** appends the suspect turn and clears `pending_draft` and `decision`, which supersedes any older draft. **`gate`**: if `ai_may_send(repo.get_state(id) or DRAFT)` is false → `skipped_inactive` → END. The turn is kept.
- **`draft`** calls the drafter, then `check_outbound_text`, and builds a `DraftPending` (`draft_id=new_id("drf")`, `model=drafter.model_name`). It publishes to `draft.pending` even when the draft is blocked, so the officer can edit it. `DrafterError` propagates.
- **`review`** contains only `interrupt(pending_draft.model_dump(mode="json", by_alias=True))`. The resume value is validated as `DraftDecision` and stored in `decision`.
- **`dispatch`** checks, in order:
  1. `reject` → `rejected`.
  2. The text is `edited_text or draft.text`, re-checked → `blocked_by_policy`.
  3. The engagement is re-read and must be active → otherwise `engagement_inactive_at_dispatch`.
  4. It publishes `OutboundRequest(request_id=new_id("req"), not_before=clock(), origin="ai_approved", decision_trace_id=draft_id, approved_by=officer_id, policy_verdict="send", …)` to `msg.outbound.request`, appends the `ai` turn (`message_id=request_id`), and returns `sent`.
- **`handle_decision`** returns `stale_decision` without resuming unless `state.next == ("review",)` and the pending `draft_id` matches. Otherwise it resumes with `Command(resume=decision.model_dump(mode="json", by_alias=True))` and returns `outcome`.

- [ ] **Step 1: Write failing tests** (`InMemorySaver`, `FakeDrafter(replies | Exception)` that records its `turns` argument, `InMemoryEngagementRepo`, `RecordingPublisher`):
  - `test_inbound_produces_pending_draft_and_no_send` and `test_approve_publishes_outbound_request` (`approved_by`, text, `decision_trace_id == draft_id`, verdict `send`).
  - `test_edit_sends_officer_text`, `test_reject_sends_nothing` and `test_edit_adding_link_is_blocked`.
  - `test_paused_engagement_skips_draft_but_keeps_turn` and `test_unassigned_and_non_suspect_ignored`.
  - `test_duplicate_inbound_keeps_pending_draft` and `test_new_inbound_supersedes_pending_draft` (a decision on draft 1 → `stale_decision`, nothing sent; the second drafter call saw both suspect turns; draft 2 → `sent`).
  - `test_approve_after_pause_sends_nothing` and `test_ai_turn_in_history_after_send`.
- [ ] **Step 2:** Run `pytest services/conversation/tests/test_graph.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `ports.py` and `graph.py`.
- [ ] **Step 4:** Run `pytest services/conversation -v -m "not integration"`. Expected: all PASS.
- [ ] **Step 5:** Commit `feat(conversation): langgraph skeleton with officer approval interrupt`.

---

### Task 9: Redis runner, the dev mode that wires everything together, and the CLI

**Files:** Create `src/thoondil_conversation/{runner,cli,__main__}.py`. Test `tests/test_runner.py` (fakeredis; runs here) and `tests/test_integration.py` (marked `integration`; teammate).

**Interfaces:**
- `DEADLETTER = "deadletter.conversation"`
- `Runner(r, graph, settings, sleep=time.sleep)` with:
  - `ensure_groups()`: `XGROUP CREATE <topic> <group> 0 MKSTREAM` for `msg.inbound` and `draft.decision`, ignoring `BUSYGROUP`.
  - `run_once() -> int` returns the number of entries acked.
    - It reads this consumer's own pending entries (id `"0"`) first. Only when there are none does it read `">"` with `COUNT 10`, using `BLOCK settings.block_ms` only when `block_ms` is not `None`.
    - Each entry is decoded with `TOPIC_MODEL[stream]` and routed to `handle_inbound` or `handle_decision`.
    - Success → XACK. `ContractError` → XADD to `DEADLETTER` with `{stream, entry_id, error, payload}`, then XACK.
    - `DrafterError`, `redis.ConnectionError` or `psycopg.OperationalError` → log, leave un-acked, stop the batch, `sleep(retry_backoff_s)`.
  - `run_forever(stop: threading.Event | None = None)`: sleeps `idle_sleep_s` after an empty read when `block_ms is None`.
- `cli.py` (argparse; `python -m thoondil_conversation <cmd>`):
  - **`dev [--port 8765]`:** `create_dev_app(seed_demo=False)`; graph on `InMemorySaver` with `StubDrafter`, the app's repo and `RedisPublisher(app.state.redis)`; `Runner` on `app.state.redis` with `block_ms=None`, in a daemon thread; then `uvicorn.run(app, host="127.0.0.1", port=port)`. No Docker and no LLM.
  - **`run`:** live mode. Loads `Settings`, then `make_drafter(settings).check_ready()` (exit 2 with the message on failure), then `PostgresSaver.from_conn_string(database_url)` as a context manager with `.setup()`. It builds the graph with `RedisPublisher(redis.from_url(...))` and `PostgresEngagementRepo`, then runs `ensure_groups()` and `run_forever()`.
  - **`console`:** live console, `create_app` over real Redis and Postgres with `meta={"mode": "live", "drafter": settings.drafter}`.
  - **`seed-engagement --id --case-ref --state`** (upsert) and **`set-state <id> <state>`**.
  - All of this is synchronous: async psycopg does not run on the default Windows event loop.
- `.claude/launch.json`: the `console` config switches to `.venv/Scripts/python.exe -m thoondil_conversation dev --port 8765`.

- [ ] **Step 1: Write failing tests:**
  - `test_runner.py` (fakeredis, `InMemorySaver`, `FakeDrafter`, `block_ms=None`):
    - `test_inbound_to_draft_to_outbound` (XADD inbound → `run_once` → a draft and an ack; XADD approve → `run_once` → an outbound request; `XPENDING` empty).
    - `test_poison_entry_goes_to_deadletter`.
    - `test_drafter_failure_leaves_message_pending` (pending count 1; `sleep(retry_backoff_s)` called; with a working drafter, the next `run_once` publishes and acks).
    - `test_ensure_groups_idempotent`.
  - `test_integration.py` (Docker; teammate): `test_postgres_engagement_repo_roundtrip` and `test_postgres_checkpointer_survives_restart`.
- [ ] **Step 2:** Run `pytest services/conversation/tests/test_runner.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `runner.py`, `cli.py` and `__main__.py`, and update `launch.json`.
- [ ] **Step 4:** Run `pytest contracts services/conversation -v -m "not integration"`. Expected: all PASS.
- [ ] **Step 5: Browser smoke on this laptop.** Open the `console` preview (dev mode).
  1. Simulate "Hi sis, part time job iruku, daily 500 rs earn pannalam" in `conv_demo_1` → within about 2 s a STUB draft appears.
  2. Approve with officer `OFC-1` → the transcript shows the AI reply with `approved_by OFC-1`.
  3. Pause `eng_demo` and simulate again → no draft. Resume, simulate → a draft. Simulate once more before deciding → the first draft disappears (superseded).
- [ ] **Step 6:** Commit `feat(conversation): redis runner, dev mode, CLI`.
- [ ] **Step 7 (teammate laptop, not here):**
  1. `docker compose --profile llm up -d`; set `DRAFTER=ollama` in `.env`.
  2. Run `python -m thoondil_conversation seed-engagement --id eng_demo --case-ref TNCCPS/2026/DEMO --state active`, then `run`, then `console` in separate terminals.
  3. Simulate a Tanglish message → a Qwen3 draft (no link, short, same language) appears within about 60 s.
  4. Approve → the `msg.outbound.request` entry carries `approved_by`. Restart `run` while a draft is pending, then approve → it is still sent.
  5. Run `pytest -m integration`.
