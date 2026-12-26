import redis
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.schemas import (
    CaseControl, ControlCommand as C, DraftPending, EngagementState as S, OutboundRequest, decode, topics,
)
from app.config import Settings
from app.modules.agent.drafter import DrafterError, StubDrafter
from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.agent.graph import AgentDeps, build_graph
from app.modules.agent.ports import RedisPublisher
from app.modules.agent.runner import DEADLETTER, Runner
from app.modules.agent.service import ConversationService
from app.modules.agent.stores import RedisConversationIndex, RedisManualTurnStore

from factories import T0, make_decision, make_msg, make_outbound, xadd


class FlakyDrafter(StubDrafter):
    def __init__(self):
        self.down = False
        self.retry_after_s = None
        self.seen = []  # the messages of every attempt

    def draft(self, turns, missing=None, persona=None, plan=None):
        self.seen.append([t["text"] for t in turns])
        if self.down:
            raise DrafterError("ollama down", self.retry_after_s)
        return super().draft(turns, missing)


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def setup(r):
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    drafter = FlakyDrafter()
    deps = AgentDeps(drafter=drafter, engagements=repo, publisher=RedisPublisher(r), clock=lambda: T0)
    service = ConversationService(build_graph(deps, InMemorySaver()), RedisPublisher(r))
    sleeps = []
    settings = Settings(_env_file=None, block_ms=None, retry_backoff_s=7, consumer_name="test-1")
    runner = Runner(r, service.handle, service.streams, settings, sleep=sleeps.append, clock=Clock())
    runner.ensure_groups()
    return runner, drafter, sleeps


@pytest.fixture
def outage(r):
    """An agent with officer replies and case.control, whose drafter can go down."""
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    drafter, publisher = FlakyDrafter(), RedisPublisher(r)
    manual, index = RedisManualTurnStore(r), RedisConversationIndex(r)
    deps = AgentDeps(drafter=drafter, engagements=repo, publisher=publisher, clock=lambda: T0, manual=manual)
    service = ConversationService(build_graph(deps, InMemorySaver()), publisher, manual=manual, conversations=index)
    runner = Runner(r, service.handle, service.streams,
                    Settings(_env_file=None, block_ms=None, retry_backoff_s=7, consumer_name="test-1"),
                    sleep=lambda s: pytest.fail("the whole agent waited"), clock=Clock())
    runner.ensure_groups()
    return runner, drafter, repo


def control(r, repo, command, state):
    repo.set_state("eng_1", state)
    xadd(r, topics.CASE_CONTROL, CaseControl(
        command_id=f"cmd_{command.value}", case_ref="TNCCPS/2026/0001", engagement_id="eng_1",
        command=command, issued_by="OFC-1", issued_at=T0))


def stream(r, topic, model):
    return [decode(fields, model) for _, fields in r.xrange(topic)]


def pending_count(r, topic):
    return r.xpending(topic, "conversation-agent")["pending"]


def test_inbound_to_draft_to_outbound(r, setup):
    runner, _, _ = setup
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "Hi sis"))
    assert runner.run_once() == 1
    [draft] = stream(r, topics.DRAFT_PENDING, DraftPending)
    assert draft.model == "stub" and draft.in_reply_to_message_id == "msg_1"
    assert pending_count(r, topics.MSG_INBOUND) == 0

    xadd(r, topics.DRAFT_DECISION, make_decision(draft.draft_id, "conv_1", officer_id="OFC-2"))
    assert runner.run_once() == 1
    [req] = stream(r, topics.MSG_OUTBOUND_REQUEST, OutboundRequest)
    assert req.approved_by == "OFC-2" and req.text == draft.text
    assert pending_count(r, topics.DRAFT_DECISION) == 0


def test_poison_entry_goes_to_deadletter(r, setup):
    runner, _, _ = setup
    bad_id = r.xadd(topics.MSG_INBOUND, {"payload": "not json"})
    assert runner.run_once() == 1
    [(_, dead)] = r.xrange(DEADLETTER)
    assert dead["stream"] == topics.MSG_INBOUND and dead["entry_id"] == bad_id
    assert dead["payload"] == "not json" and dead["error"]
    assert pending_count(r, topics.MSG_INBOUND) == 0
    assert runner.run_once() == 0


def test_drafter_failure_leaves_message_pending(r, setup):
    runner, drafter, sleeps = setup
    drafter.down = True
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "Hi sis"))
    assert runner.run_once() == 0
    assert r.xlen(topics.DRAFT_PENDING) == 0
    assert pending_count(r, topics.MSG_INBOUND) == 1
    assert sleeps == []  # only this message waits, not the agent

    drafter.down = False
    assert runner.run_once() == 0  # not yet
    runner.clock.now += 7
    assert runner.run_once() == 1
    assert r.xlen(topics.DRAFT_PENDING) == 1
    assert pending_count(r, topics.MSG_INBOUND) == 0


def test_stale_decision_is_acked(r, setup):
    runner, _, _ = setup
    xadd(r, topics.DRAFT_DECISION, make_decision("drf_nope", "conv_9"))
    assert runner.run_once() == 1
    assert pending_count(r, topics.DRAFT_DECISION) == 0
    assert r.xlen(topics.MSG_OUTBOUND_REQUEST) == 0
    assert r.xlen(topics.DRAFT_OUTCOME) == 1


def test_ensure_groups_idempotent(r, setup):
    runner, _, _ = setup
    runner.ensure_groups()
    runner.ensure_groups()
    groups = {g["name"] for g in r.xinfo_groups(topics.MSG_INBOUND)}
    assert groups == {"conversation-agent"}


def test_messages_sent_before_start_are_processed(r):
    # The group starts at id 0, so suspect messages that arrived while the agent was down are not lost.
    xadd(r, topics.MSG_INBOUND, make_msg("msg_early", "early"))
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    deps = AgentDeps(drafter=StubDrafter(), engagements=repo, publisher=RedisPublisher(r), clock=lambda: T0)
    service = ConversationService(build_graph(deps, InMemorySaver()), RedisPublisher(r))
    runner = Runner(r, service.handle, service.streams,
                    Settings(_env_file=None, block_ms=None, consumer_name="late"), sleep=lambda s: None)
    runner.ensure_groups()
    assert runner.run_once() == 1
    assert r.xlen(topics.DRAFT_PENDING) == 1


def test_waiting_for_messages_ends_before_the_redis_client_gives_up():
    client = redis.Redis.from_url("redis://127.0.0.1:1/0")
    timeout_s = client.connection_pool.make_connection().socket_timeout
    assert timeout_s is None or Settings(_env_file=None).block_ms < timeout_s * 1000


def test_approvals_go_out_while_another_chat_waits_for_the_model(r, outage):
    runner, drafter, _ = outage
    xadd(r, topics.MSG_INBOUND, make_msg("msg_a", "Job iruku", "conv_a"))
    runner.run_once()
    [draft] = stream(r, topics.DRAFT_PENDING, DraftPending)
    drafter.down = True
    xadd(r, topics.MSG_INBOUND, make_msg("msg_b", "Loan venuma", "conv_b"))
    runner.run_once()
    xadd(r, topics.DRAFT_DECISION, make_decision(draft.draft_id, "conv_a"))
    runner.run_once()
    [sent] = stream(r, topics.MSG_OUTBOUND_REQUEST, OutboundRequest)
    assert sent.conversation_id == "conv_a"
    assert pending_count(r, topics.MSG_INBOUND) == 1  # conv_b is kept


def test_one_message_the_model_cannot_answer_does_not_hold_up_other_chats(r, outage):
    runner, drafter, _ = outage
    drafter.down = True
    xadd(r, topics.MSG_INBOUND, make_msg("msg_a", "x", "conv_a"))
    runner.run_once()
    drafter.down = False
    xadd(r, topics.MSG_INBOUND, make_msg("msg_b", "Loan venuma", "conv_b"))
    assert runner.run_once() == 1
    [draft] = stream(r, topics.DRAFT_PENDING, DraftPending)
    assert draft.conversation_id == "conv_b"


def test_new_work_is_read_even_when_a_retry_is_always_due(r, outage):
    runner, drafter, _ = outage  # e.g. a local model that needs minutes to time out
    xadd(r, topics.MSG_INBOUND, make_msg("msg_a", "Job iruku", "conv_a"))
    runner.run_once()
    [draft] = stream(r, topics.DRAFT_PENDING, DraftPending)
    drafter.down = True
    xadd(r, topics.MSG_INBOUND, make_msg("msg_b", "Loan venuma", "conv_b"))
    runner.run_once()
    runner.clock.now += 10_000
    xadd(r, topics.DRAFT_DECISION, make_decision(draft.draft_id, "conv_a"))
    runner.run_once()
    assert r.xlen(topics.MSG_OUTBOUND_REQUEST) == 1


def test_retries_wait_as_long_as_the_model_asks_or_longer_each_time(r, outage):
    runner, drafter, _ = outage
    drafter.down = True
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1"))

    def attempts_after(seconds):
        runner.clock.now += seconds
        runner.run_once()
        return len(drafter.seen)

    assert attempts_after(0) == 1
    assert attempts_after(6) == 1 and attempts_after(1) == 2  # 7 s, then 14 s
    assert attempts_after(13) == 2
    drafter.retry_after_s = 860  # Groq's daily limit says when to come back
    assert attempts_after(1) == 3
    assert attempts_after(859) == 3 and attempts_after(1) == 4
    drafter.retry_after_s = None
    for _ in range(8):
        attempts_after(100_000)
    n = len(drafter.seen)
    assert attempts_after(299) == n and attempts_after(1) == n + 1  # never more than 5 minutes


def test_a_long_queue_does_not_hide_a_message_that_is_due(r, outage):
    runner, drafter, _ = outage
    drafter.down, drafter.retry_after_s = True, 1000
    for n in range(12):  # Redis hands out 10 at a time
        xadd(r, topics.MSG_INBOUND, make_msg(f"msg_{n}", "hi", f"conv_{n}"))
    runner.run_once()
    drafter.retry_after_s = 5
    runner.run_once()
    drafter.down = False
    runner.clock.now += 5
    assert runner.run_once() == 2
    assert {d.conversation_id for d in stream(r, topics.DRAFT_PENDING, DraftPending)} == {"conv_10", "conv_11"}


def test_messages_that_waited_get_one_draft_that_answers_them_all(r, outage):
    runner, drafter, _ = outage
    drafter.down = True
    for n in (1, 2):
        xadd(r, topics.MSG_INBOUND, make_msg(f"msg_{n}", f"text {n}"))
    runner.run_once()
    drafter.down = False
    runner.clock.now += 7
    assert runner.run_once() == 2
    [draft] = stream(r, topics.DRAFT_PENDING, DraftPending)
    assert draft.in_reply_to_message_id == "msg_2" and drafter.seen[-1] == ["text 1", "text 2"]


def test_no_draft_for_a_case_that_was_paused_while_its_message_waited(r, outage):
    runner, drafter, repo = outage
    drafter.down = True
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "text 1"))
    runner.run_once()
    control(r, repo, C.PAUSE, S.PAUSED)
    assert runner.run_once() == 1
    drafter.down = False
    runner.clock.now += 7
    assert runner.run_once() == 1
    assert r.xlen(topics.DRAFT_PENDING) == 0

    control(r, repo, C.RESUME, S.ACTIVE)
    runner.run_once()
    [draft] = stream(r, topics.DRAFT_PENDING, DraftPending)
    assert draft.in_reply_to_message_id == "msg_1"


def test_one_draft_when_the_case_was_paused_and_resumed_while_the_message_waited(r, outage):
    runner, drafter, repo = outage
    drafter.down = True
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "text 1"))
    runner.run_once()
    control(r, repo, C.PAUSE, S.PAUSED)
    runner.run_once()
    control(r, repo, C.RESUME, S.ACTIVE)
    runner.run_once()  # still down: the command waits too
    drafter.down = False
    runner.clock.now += 7
    runner.run_once()
    assert r.xlen(topics.DRAFT_PENDING) == 1
    assert pending_count(r, topics.MSG_INBOUND) == pending_count(r, topics.CASE_CONTROL) == 0


def test_no_draft_when_the_officer_answered_while_the_message_waited(r, outage):
    runner, drafter, repo = outage
    drafter.down = True
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "text 1"))
    runner.run_once()
    control(r, repo, C.TAKEOVER, S.TAKEN_OVER)
    xadd(r, topics.MSG_OUTBOUND_REQUEST, make_outbound("req_m", "conv_1", "Officer reply").model_copy(
        update={"origin": "human_manual", "decision_trace_id": None}))
    runner.run_once()
    control(r, repo, C.RESUME, S.ACTIVE)
    drafter.down = False
    runner.run_once()
    runner.clock.now += 7
    runner.run_once()
    assert r.xlen(topics.DRAFT_PENDING) == 0 and pending_count(r, topics.MSG_INBOUND) == 0

    xadd(r, topics.MSG_INBOUND, make_msg("msg_2", "text 2"))
    runner.run_once()
    assert drafter.seen[-1] == ["text 1", "Officer reply", "text 2"]


def test_redis_or_postgres_trouble_still_pauses_the_whole_agent(r):
    calls, sleeps = [], []

    def handler(_, fields):
        calls.append(fields["payload"])
        raise redis.ConnectionError("down")

    runner = Runner(r, handler, ("s",), Settings(_env_file=None, block_ms=None, retry_backoff_s=7),
                    sleep=sleeps.append)
    runner.ensure_groups()
    r.xadd("s", {"payload": "1"})
    r.xadd("s", {"payload": "2"})
    assert runner.run_once() == 0 and calls == ["1"] and sleeps == [7]
