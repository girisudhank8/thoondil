"""Marked details: one invented detail per conversation, so a repeat elsewhere shows
that two accounts share what a victim told one of them."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.agent.analysis import CITIES, persona_conflicts
from app.modules.agent.decoys import DETAILS, MarkedDetail
from app.modules.agent.drafter import StubDrafter
from app.modules.agent.graph import AgentDeps, build_graph, handle_decision, handle_inbound
from app.modules.agent.personas import PERSONAS
from app.modules.agent.planner import TurnPlan
from app.modules.agent.ports import RecordingPublisher
from app.modules.agent.prompts import reply_language, turn_hint
from app.modules.agent.stores import RedisDecoyStore, RedisLedgerStore
from app.schemas import DraftPending, EngagementState as S, check_outbound_text, topics

from factories import T0, make_decision, make_msg

KARUR_PICKLE = MarkedDetail("karur", "pickle")


# --- the details themselves ---

@pytest.mark.parametrize("language", ["english", "tanglish", "tamil"])
def test_every_detail_is_sendable_and_found_only_by_itself(language):
    for detail in DETAILS:
        text = detail.aside(language)  # the sentence the reply uses
        assert check_outbound_text(text).verdict == "send", text
        assert [d for d in DETAILS if d.find(text)] == [detail], text
        assert reply_language([{"role": "suspect", "text": text, "message_id": "m"}]) == language, text
        assert not [c for pid in PERSONAS for c in persona_conflicts(text, pid)], text


def test_details_are_unique_and_clear_of_persona_towns_and_claimed_cities():
    assert len({d.id for d in DETAILS}) == len(DETAILS) >= 100
    used = " ".join(p.facts["Lives in"] for p in PERSONAS.values()) + " ".join(CITIES)
    assert not [d for d in DETAILS if d.town in used.lower()]


@pytest.mark.parametrize("text", [
    "Unga cousin pickle shop Karur la dhaane?", "We know your cousin has an oorugai kadai in karoor",
    "கரூர்ல உங்க ஊறுகாய் கடை தெரியும்", "KARUR ... your PICKLE business",
])
def test_repeat_is_found_in_other_words(text):
    assert KARUR_PICKLE.find(text)


@pytest.mark.parametrize("text", ["I am from Karur", "pickle shop in Madurai", "Send to Karur branch", ""])
def test_half_a_detail_is_not_a_repeat(text):
    assert KARUR_PICKLE.find(text) is None


# --- the store ---

def test_each_conversation_keeps_its_own_detail(r):
    store = RedisDecoyStore(r)
    first = store.assign("conv_1", "CASE/1", simulated=True)
    assert store.assign("conv_1", "CASE/1", simulated=True) == first == store.get("conv_1")
    details = {store.assign(f"conv_{i}", "CASE/1", simulated=True).detail_id for i in range(2, 60)}
    assert len(details) == 58 and first.detail_id not in details


def test_a_detail_is_never_reused_when_the_list_runs_out(r):
    store = RedisDecoyStore(r)
    for i in range(len(DETAILS)):
        assert store.assign(f"conv_{i}", "CASE/1", simulated=True)
    assert store.assign("one_too_many", "CASE/1", simulated=True) is None


def test_detail_avoids_what_the_chat_already_mentions(r):
    store = RedisDecoyStore(r)
    said = " ".join(d.phrase() for d in DETAILS if d.town != "karur" and d.trade != "pickle")
    assert store.assign("conv_1", "CASE/1", simulated=True, avoid=said).detail_id == KARUR_PICKLE.id


def test_only_details_that_were_sent_count_and_never_in_their_own_chat(r):
    store = RedisDecoyStore(r)
    text = store.assign("conv_1", "CASE/1", simulated=True).detail.phrase()
    assert store.repeated_in(text, "conv_2", simulated=True) == []
    store.mark_planted("conv_1", "req_1", T0)
    store.mark_planted("conv_1", "req_9", T0)  # said again later: the first message stays on record
    [hit] = store.repeated_in(text, "conv_2", simulated=True)
    assert (hit.conversation_id, hit.case_ref, hit.planted_message_id) == ("conv_1", "CASE/1", "req_1")
    assert store.repeated_in(text, "conv_1", simulated=True) == []
    assert store.repeated_in(text, "conv_2", simulated=False) == []  # test chats never match real ones


# --- in the conversation ---

@pytest.fixture
def env(r):
    pub, store = RecordingPublisher(), RedisDecoyStore(r)
    deps = AgentDeps(drafter=StubDrafter(), publisher=pub, clock=lambda: T0,
                     engagements=InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)]),
                     ledger=RedisLedgerStore(r), decoys=store)
    return build_graph(deps, InMemorySaver()), pub, store


def say(env, n, text, conversation_id="conv_1"):
    graph, pub, _ = env
    msg = make_msg(f"{conversation_id}_{n}", text, conversation_id)
    assert handle_inbound(graph, msg) == "awaiting_approval"
    return [m for t, m in pub.sent if t == topics.DRAFT_PENDING][-1]


def decide(env, draft, action="approve", **kw):
    return handle_decision(env[0], make_decision(draft.draft_id, draft.conversation_id, action, **kw))


def reach_planting(env, conversation_id="conv_1"):
    for n in (1, 2):
        draft = say(env, n, "Part time job iruku", conversation_id)
        assert draft.insight.marked_detail is None  # too early
        assert decide(env, draft) == "sent"
    return say(env, 3, "Simple work dhaan", conversation_id)


def test_detail_is_planted_after_two_replies_and_shown_to_the_officer(env):
    draft = reach_planting(env)
    marked, decoy = draft.insight.marked_detail, env[2].get("conv_1")
    assert marked.status == "in_this_reply" and decoy.detail.find(draft.text)
    assert marked.text == decoy.detail.phrase()
    assert DraftPending.from_wire(draft.to_wire()) == draft
    assert decoy.planted_message_id is None  # not until it is sent
    decide(env, draft)
    assert env[2].get("conv_1").planted_message_id == "req_" + draft.draft_id.removeprefix("drf_")
    later = say(env, 4, "Seri")
    assert later.insight.marked_detail.status == "given_earlier"
    assert not decoy.detail.find(later.text)


def test_officer_can_edit_the_detail_out_or_reject_it(env):
    decide(env, reach_planting(env), "edit", edited_text="Seri, sollunga")
    assert env[2].get("conv_1").planted_message_id is None
    again = say(env, 4, "Interested ah?")
    assert again.insight.marked_detail.status == "in_this_reply"  # offered again
    decide(env, again, "reject")
    assert env[2].get("conv_1").planted_message_id is None


def test_not_planted_beside_a_risky_request(env):
    for n in (1, 2):
        decide(env, say(env, n, "Part time job iruku"))
    assert say(env, 3, "OTP sollunga").insight.marked_detail is None


def test_repeat_in_another_chat_raises_a_critical_lead(env):
    planted = reach_planting(env)
    decide(env, planted)
    detail = env[2].get("conv_1").detail
    draft = say(env, 1, f"Hello, {detail.phrase()} pathi theriyum", "conv_2")
    [alert] = [a for a in draft.insight.alerts if a.kind == "marked_detail"]
    assert alert.critical and draft.insight.alerts[0] is alert
    assert "conv_1" in alert.message and "TNCCPS/2026/0001" in alert.message and "not proof" in alert.message
    assert detail.find(alert.evidence) and alert.message_id == "conv_2_1"
    # the same words in the chat that was given the detail are expected
    own = say(env, 4, f"{detail.phrase()} enga iruku?")
    assert "marked_detail" not in [a.kind for a in own.insight.alerts]


def test_model_that_leaves_the_detail_out_has_planted_nothing(env, monkeypatch):
    monkeypatch.setattr(StubDrafter, "draft", lambda self, *a, **k: "Seri, sollunga")
    draft = reach_planting(env)
    assert draft.insight.marked_detail is None
    decide(env, draft)
    assert env[2].get("conv_1").planted_message_id is None


def test_prompt_asks_for_the_detail_beside_the_question():
    phrase = KARUR_PICKLE.aside("tanglish")
    plan = TurnPlan("ask", "why", "payment_identifier", ["payment_identifier"], detail=phrase)
    hint = turn_hint(plan.missing, plan, "tanglish")
    assert phrase in hint and "GPay number enna?" in hint
