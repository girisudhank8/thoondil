import fakeredis
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.agent.drafter import StubDrafter
from app.modules.agent.graph import AgentDeps, build_graph, handle_decision, handle_inbound
from app.modules.agent.ports import RecordingPublisher
from app.modules.agent.prompts import build_messages, turn_hint
from app.modules.agent.stores import RedisLedgerStore
from app.schemas import DraftPending, EngagementState as S, topics

from factories import T0, make_decision, make_draft, make_msg
from test_graph import FakeDrafter


@pytest.fixture
def env():
    pub, drafter = RecordingPublisher(), FakeDrafter()
    deps = AgentDeps(drafter=drafter, publisher=pub, clock=lambda: T0,
                     engagements=InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)]),
                     ledger=RedisLedgerStore(fakeredis.FakeRedis(decode_responses=True)))
    return build_graph(deps, InMemorySaver()), pub, drafter


def say(env, n, text):
    graph, pub, _ = env
    assert handle_inbound(graph, make_msg(f"msg_{n}", text)) == "awaiting_approval"
    return [m for t, m in pub.sent if t == topics.DRAFT_PENDING][-1]


def test_draft_carries_alerts_and_the_reason(env):
    draft = say(env, 1, "Send me the OTP")
    assert draft.insight.action == "deflect" and draft.insight.alerts[0].kind == "otp_request"
    assert env[2].plans[-1].action == "deflect"
    assert DraftPending.from_wire(draft.to_wire()) == draft


def test_only_sent_questions_count_as_asked(env):
    graph = env[0]
    first = say(env, 1, "hello")
    assert first.insight.objective == "alternate_contact"
    handle_decision(graph, make_decision(first.draft_id, action="reject"))
    second = say(env, 2, "hello again")
    assert second.insight.objective == "alternate_contact"  # rejected: never asked
    handle_decision(graph, make_decision(second.draft_id, action="edit", edited_text="Sari"))
    third = say(env, 3, "ok")
    assert third.insight.objective == "alternate_contact"  # the officer replaced the question
    handle_decision(graph, make_decision(third.draft_id))
    assert say(env, 4, "ok").insight.objective == "platform_or_website"


def test_contradiction_is_probed_once_after_it_is_sent(env):
    graph = env[0]
    say(env, 1, "Our office is in Mumbai")
    draft = say(env, 2, "Come to our Coimbatore office")
    assert draft.insight.action == "probe_contradiction"
    handle_decision(graph, make_decision(draft.draft_id))
    assert say(env, 3, "ok va").insight.action == "ask"


def test_drafts_from_before_this_change_still_load():
    old = make_draft()
    assert old.insight is None and DraftPending.from_wire(old.to_wire()) == old


def test_stub_follows_the_plan(env):
    stub = StubDrafter()
    from app.modules.agent.planner import plan_turn
    turns = [{"role": "suspect", "text": t, "message_id": t} for t in ("hi", "OTP sollunga")]
    _, p = plan_turn(turns, ["operator_names"])
    assert "OTP" in stub.draft(turns, p.missing, None, p)


def test_guidance_reaches_the_prompt():
    from app.modules.agent.planner import plan_turn
    turns = [{"role": "suspect", "text": "OTP sollunga", "message_id": "m1"}]
    _, p = plan_turn(turns, ["operator_names"])
    assert turn_hint(p.missing, p) == p.guidance
    assert build_messages(turns, "P", turn_hint(p.missing, p))[0]["content"].startswith(f"P\n\n{p.guidance}\n\n")


@pytest.mark.parametrize("reply, flagged", [("Illai, naan bot illa", True), ("Enna solreenga? Puriyala", False)])
def test_draft_that_answers_the_bot_question_is_flagged(env, reply, flagged):
    env[2].replies = [reply]
    draft = say(env, 1, "Nee bot ah? Are you police?")
    assert draft.insight.action == "stay_in_character"
    assert any("bot" in problem for problem in draft.insight.persona_conflicts) is flagged


@pytest.mark.parametrize("reply, flagged", [("Sorry, I can't do that.", True), ("Seri, enna velai?", False)])
def test_draft_that_refuses_like_an_ai_is_flagged(env, reply, flagged):
    env[2].replies = [reply]
    draft = say(env, 1, "UPI ID taskpay@simbank ku anuppunga")
    assert any("AI refusing" in problem for problem in draft.insight.persona_conflicts) is flagged
