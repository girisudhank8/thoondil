"""The agent's reaction to case.control: cancel pending drafts when the AI must
stop, draft afresh on resume."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.agent.graph import AgentDeps, build_graph
from app.modules.agent.ports import RecordingPublisher
from app.modules.agent.service import ConversationService
from app.modules.agent.stores import RedisConversationIndex, RedisManualTurnStore
from app.schemas import CaseControl, ControlCommand as C, EngagementState as S, encode, topics

from factories import T0, make_decision, make_msg, make_outbound
from test_graph import FakeDrafter

TARGET = {C.PAUSE: S.PAUSED, C.TAKEOVER: S.TAKEN_OVER, C.TERMINATE: S.TERMINATED, C.RESUME: S.ACTIVE}


@pytest.fixture
def env(r):
    repo = InMemoryEngagementRepo([
        EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE),
        EngagementRow("eng_2", "TNCCPS/2026/0002", S.ACTIVE),
    ])
    pub, drafter = RecordingPublisher(), FakeDrafter()
    manual, index = RedisManualTurnStore(r), RedisConversationIndex(r)
    deps = AgentDeps(drafter=drafter, engagements=repo, publisher=pub, clock=lambda: T0, manual=manual)
    svc = ConversationService(build_graph(deps, InMemorySaver()), pub, manual=manual,
                              conversations=index, clock=lambda: T0)
    return svc, pub, drafter, repo


def published(pub, topic):
    return [m for t, m in pub.sent if t == topic]


def inbound(svc, msg_id, conversation_id="conv_1", engagement_id="eng_1"):
    case = "TNCCPS/2026/0001" if engagement_id == "eng_1" else "TNCCPS/2026/0002"
    return svc.handle(topics.MSG_INBOUND, encode(make_msg(
        msg_id, f"text of {msg_id}", conversation_id=conversation_id,
        engagement_id=engagement_id, case_ref=case)))


def control(svc, repo, command, engagement_id="eng_1", officer="OFC-9", command_id="cmd_1"):
    if repo.get_state(engagement_id) != TARGET[command]:  # a redelivery finds it already moved
        repo.set_state(engagement_id, TARGET[command])  # Module 4 / the console moves the state first
    return svc.handle(topics.CASE_CONTROL, encode(CaseControl(
        command_id=command_id, case_ref="TNCCPS/2026/0001", engagement_id=engagement_id,
        command=command, issued_by=officer, issued_at=T0)))


def officer_reply(svc, request_id, text, conversation_id="conv_1"):
    req = make_outbound(request_id, conversation_id, text).model_copy(
        update={"origin": "human_manual", "decision_trace_id": None})
    return svc.handle(topics.MSG_OUTBOUND_REQUEST, encode(req))


@pytest.mark.parametrize("command", [C.PAUSE, C.TAKEOVER, C.TERMINATE])
def test_stop_commands_cancel_the_pending_draft(env, command):
    svc, pub, _, repo = env
    inbound(svc, "msg_1")
    [draft] = published(pub, topics.DRAFT_PENDING)
    assert control(svc, repo, command) == "cancelled:1"
    [outcome] = published(pub, topics.DRAFT_OUTCOME)
    assert (outcome.draft_id, outcome.outcome, outcome.officer_id) == (draft.draft_id, "cancelled", "OFC-9")
    assert outcome.conversation_id == "conv_1" and outcome.request_id is None


def test_cancelled_draft_cannot_be_approved_later(env):
    svc, pub, _, repo = env
    inbound(svc, "msg_1")
    [draft] = published(pub, topics.DRAFT_PENDING)
    control(svc, repo, C.TAKEOVER)
    repo.set_state("eng_1", S.ACTIVE)
    decision = make_decision(draft.draft_id, "conv_1", "approve", "OFC-1")
    assert svc.handle(topics.DRAFT_DECISION, encode(decision)) == "stale_decision"
    assert published(pub, topics.MSG_OUTBOUND_REQUEST) == []


def test_redelivered_stop_command_changes_nothing(env):
    svc, pub, _, repo = env
    inbound(svc, "msg_1")
    control(svc, repo, C.TAKEOVER)
    assert control(svc, repo, C.TAKEOVER) == "cancelled:0"
    assert len(published(pub, topics.DRAFT_OUTCOME)) == 1


def test_stop_command_touches_only_its_engagement(env):
    svc, pub, _, repo = env
    inbound(svc, "msg_1")
    inbound(svc, "msg_9", conversation_id="conv_9", engagement_id="eng_2")
    assert control(svc, repo, C.PAUSE, engagement_id="eng_2") == "cancelled:1"
    [outcome] = published(pub, topics.DRAFT_OUTCOME)
    assert outcome.conversation_id == "conv_9"


def test_resume_after_pause_drafts_a_fresh_reply(env):
    svc, pub, _, repo = env
    inbound(svc, "msg_1")
    control(svc, repo, C.PAUSE)
    assert control(svc, repo, C.RESUME, command_id="cmd_2") == "redrafted:1"
    old, new = published(pub, topics.DRAFT_PENDING)
    assert new.draft_id != old.draft_id and new.in_reply_to_message_id == "msg_1"


def test_resume_after_takeover_knows_the_officer_turns(env):
    svc, pub, drafter, repo = env
    inbound(svc, "msg_1")
    control(svc, repo, C.TAKEOVER)
    officer_reply(svc, "req_m1", "Sollunga, enna velai?")
    assert inbound(svc, "msg_2") == "skipped_inactive"  # suspect answers the officer
    assert control(svc, repo, C.RESUME, command_id="cmd_2") == "redrafted:1"
    new = published(pub, topics.DRAFT_PENDING)[-1]
    assert new.in_reply_to_message_id == "msg_2"
    assert [t["role"] for t in drafter.calls[-1]] == ["suspect", "investigator", "suspect"]
    # A second resume (redelivery) finds the draft already waiting.
    assert control(svc, repo, C.RESUME, command_id="cmd_2") == "redrafted:0"
    assert len(published(pub, topics.DRAFT_PENDING)) == 2


def test_resume_when_the_officer_spoke_last_waits_for_the_suspect(env):
    svc, pub, _, repo = env
    inbound(svc, "msg_1")
    control(svc, repo, C.TAKEOVER)
    officer_reply(svc, "req_m1", "Sollunga, enna velai?")
    assert control(svc, repo, C.RESUME, command_id="cmd_2") == "redrafted:0"
    assert len(published(pub, topics.DRAFT_PENDING)) == 1
    # The next suspect message is answered as usual, with the officer turn in the history.
    assert inbound(svc, "msg_2") == "awaiting_approval"


def test_control_stream_needs_the_index(env):
    svc, *_ = env
    s = svc.streams
    assert s.index(topics.MSG_INBOUND) < s.index(topics.CASE_CONTROL) < s.index(topics.DRAFT_DECISION)
    plain = ConversationService(svc.graph, RecordingPublisher())
    assert topics.CASE_CONTROL not in plain.streams
