import redis
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.schemas import DraftPending, EngagementState as S, OutboundRequest, decode, topics
from app.config import Settings
from app.modules.agent.drafter import DrafterError, StubDrafter
from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.agent.graph import AgentDeps, build_graph
from app.modules.agent.ports import RedisPublisher
from app.modules.agent.runner import DEADLETTER, Runner
from app.modules.agent.service import ConversationService

from factories import T0, make_decision, make_msg, xadd


class FlakyDrafter(StubDrafter):
    def __init__(self):
        self.down = False

    def draft(self, turns, missing=None, persona=None, plan=None):
        if self.down:
            raise DrafterError("ollama down")
        return super().draft(turns, missing)


@pytest.fixture
def setup(r):
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    drafter = FlakyDrafter()
    deps = AgentDeps(drafter=drafter, engagements=repo, publisher=RedisPublisher(r), clock=lambda: T0)
    service = ConversationService(build_graph(deps, InMemorySaver()), RedisPublisher(r))
    sleeps = []
    settings = Settings(_env_file=None, block_ms=None, retry_backoff_s=7, consumer_name="test-1")
    runner = Runner(r, service.handle, service.streams, settings, sleep=sleeps.append)
    runner.ensure_groups()
    return runner, drafter, sleeps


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
    assert sleeps == [7]

    drafter.down = False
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
