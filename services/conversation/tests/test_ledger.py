import ollama
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from thoondil_contracts import EngagementState as S, encode, topics
from thoondil_conversation.drafter import (
    STUB_DONE,
    STUB_OPENER,
    STUB_REPLIES,
    STUB_SLOT_REPLIES,
    OllamaDrafter,
    StubDrafter,
)
from thoondil_conversation.engagements import EngagementRow, InMemoryEngagementRepo
from thoondil_conversation.graph import AgentDeps, build_graph
from thoondil_conversation.ports import RecordingPublisher
from thoondil_conversation.prompts import PERSONA_DEFAULT, SLOT_PHRASES, build_messages, objectives_hint
from thoondil_conversation.service import ConversationService
from thoondil_conversation.stores import RedisLedgerStore

from factories import T0, make_indicators

ALL = ["payment_identifier", "alternate_contact", "platform_or_website", "operator_names",
       "claimed_location"]


@pytest.fixture
def ledger(r):
    return RedisLedgerStore(r)


def test_ledger_add_and_missing(ledger):
    assert ledger.missing("conv_1") == ALL
    assert ledger.add(make_indicators([("ind_1", "upi_id", "quickdeals@okaxis")])) == 1
    assert ledger.missing("conv_1") == ALL[1:]
    [entry] = ledger.entries("conv_1")
    assert (entry.slot, entry.type, entry.value, entry.cls) == (
        "payment_identifier", "upi_id", "quickdeals@okaxis", "observed")
    assert entry.source_message_id == "msg_1" and entry.detector == "test"


def test_ledger_dedupes_by_indicator_id(ledger):
    ev = make_indicators([("ind_1", "upi_id", "a@okaxis"), ("ind_2", "phone", "9876543210")])
    assert ledger.add(ev) == 2
    assert ledger.add(ev) == 0  # redelivery, or the llm pass repeating an indicator
    assert len(ledger.entries("conv_1")) == 2
    assert ledger.missing("conv_1") == ALL[2:]


def test_unknown_indicator_type_ignored(ledger):
    assert ledger.add(make_indicators([("ind_1", "upi_handle_app", "Google Pay")])) == 0
    assert ledger.entries("conv_1") == []
    assert ledger.missing("conv_1") == ALL


def test_ledger_isolated_per_conversation(ledger):
    ledger.add(make_indicators([("ind_1", "upi_id", "a@okaxis")], conversation_id="conv_a"))
    assert ledger.missing("conv_b") == ALL
    assert ledger.entries("conv_b") == []


def test_ledger_entries_ordered_by_slot_priority(ledger):
    ledger.add(make_indicators([("ind_1", "claimed_location", "Kolkata", "claim"),
                                ("ind_2", "phone", "9876543210"),
                                ("ind_3", "upi_id", "z@okaxis"),
                                ("ind_4", "upi_id", "a@okaxis")]))
    assert [e.value for e in ledger.entries("conv_1")] == [
        "a@okaxis", "z@okaxis", "9876543210", "Kolkata"]


def test_objectives_hint_text():
    assert objectives_hint([]) is None
    hint = objectives_hint(["payment_identifier", "claimed_location"])
    assert hint == ("You still do not know: " + SLOT_PHRASES["payment_identifier"] + "; "
                    + SLOT_PHRASES["claimed_location"]
                    + ". If it fits naturally, steer toward the first one. Ask for only one thing at a time.")


def test_build_messages_appends_hint():
    turns = [{"role": "suspect", "text": "hi", "message_id": "m1"}]
    assert build_messages(turns, "P")[0]["content"] == "P"
    assert build_messages(turns, "P", hint="H")[0]["content"] == "P\n\nH"


def turns(n):
    return [{"role": "suspect", "text": f"t{i}", "message_id": f"m{i}"} for i in range(n)]


def test_stub_uses_missing_slots():
    stub = StubDrafter()
    assert stub.draft(turns(1), ALL) == STUB_OPENER
    assert stub.draft(turns(2), ALL) == STUB_SLOT_REPLIES["payment_identifier"]
    assert stub.draft(turns(3), ALL[1:]) == STUB_SLOT_REPLIES["alternate_contact"]
    assert stub.draft(turns(4), []) == STUB_DONE
    assert stub.draft(turns(2)) == STUB_REPLIES[1]  # no ledger: Day 1 cycle
    assert stub.draft(turns(2), None) == STUB_REPLIES[1]


class FakeMessage:
    def __init__(self, content):
        self.message = type("M", (), {"content": content})()


def test_ollama_passes_hint_in_system_prompt(monkeypatch):
    seen = {}

    def chat(self, *args, **kwargs):
        seen.update(kwargs)
        return FakeMessage("Enna velai?")

    monkeypatch.setattr(ollama.Client, "chat", chat)
    d = OllamaDrafter("qwen3:8b", "http://localhost:11434", 5)
    d.draft(turns(1), ["alternate_contact"])
    assert seen["messages"][0]["content"] == PERSONA_DEFAULT + "\n\n" + objectives_hint(["alternate_contact"])
    d.draft(turns(1), [])
    assert seen["messages"][0]["content"] == PERSONA_DEFAULT


def test_indicators_update_ledger(r, ledger):
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    pub = RecordingPublisher()
    deps = AgentDeps(drafter=StubDrafter(), engagements=repo, publisher=pub, clock=lambda: T0)
    svc = ConversationService(build_graph(deps, InMemorySaver()), pub, ledger=ledger)
    ev = make_indicators([("ind_1", "upi_id", "a@okaxis"), ("ind_2", "upi_handle_app", "GPay")])
    assert svc.handle(topics.INDICATORS_EXTRACTED, encode(ev)) == "ledger+1"
    assert svc.handle(topics.INDICATORS_EXTRACTED, encode(ev)) == "ledger+0"
    assert ledger.missing("conv_1") == ALL[1:]
