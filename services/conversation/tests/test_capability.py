from langgraph.checkpoint.memory import InMemorySaver

from thoondil_contracts import EngagementState as S, encode, topics
from thoondil_conversation.drafter import StubDrafter
from thoondil_conversation.engagements import EngagementRow, InMemoryEngagementRepo
from thoondil_conversation.graph import AgentDeps, build_graph, handle_decision, handle_inbound
from thoondil_conversation.ports import RecordingPublisher
from thoondil_conversation.service import ConversationService
from thoondil_conversation.stores import RedisCapabilityStore

from factories import T0, make_capability, make_decision, make_msg


def test_capability_keeps_newest(r):
    store = RedisCapabilityStore(r)
    assert store.put(make_capability(observed_minutes=5, closes_in_minutes=60)) is True
    assert store.put(make_capability(observed_minutes=1, closes_in_minutes=-1)) is False  # older
    assert store.get("conv_1").window_closes_at == T0.replace(hour=11)
    assert store.put(make_capability(observed_minutes=9, can_send_free_text=False)) is True
    assert store.get("conv_1").can_send_free_text is False


def test_capability_get_unknown_none(r):
    assert RedisCapabilityStore(r).get("conv_x") is None


def run_to_dispatch(r, cap=None):
    store = RedisCapabilityStore(r)
    if cap is not None:
        store.put(cap)
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    pub = RecordingPublisher()
    deps = AgentDeps(drafter=StubDrafter(), engagements=repo, publisher=pub,
                     clock=lambda: T0, capabilities=store)
    graph = build_graph(deps, InMemorySaver())
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [(_, draft)] = [(t, m) for t, m in pub.sent if t == topics.DRAFT_PENDING]
    outcome = handle_decision(graph, make_decision(draft.draft_id, "conv_1"))
    return outcome, [m for t, m in pub.sent if t == topics.MSG_OUTBOUND_REQUEST]


def test_window_closed_blocks_send(r):
    outcome, sent = run_to_dispatch(r, make_capability(closes_in_minutes=-5))
    assert outcome == "window_closed" and sent == []


def test_template_required_blocks_send(r):
    outcome, sent = run_to_dispatch(r, make_capability(template_required=True))
    assert outcome == "window_closed" and sent == []


def test_open_window_sends(r):
    outcome, sent = run_to_dispatch(r, make_capability(closes_in_minutes=30))
    assert outcome == "sent" and len(sent) == 1


def test_unknown_capability_sends(r):
    outcome, sent = run_to_dispatch(r, None)
    assert outcome == "sent" and len(sent) == 1


def test_capability_routed(r):
    store = RedisCapabilityStore(r)
    repo = InMemoryEngagementRepo([])
    pub = RecordingPublisher()
    deps = AgentDeps(drafter=StubDrafter(), engagements=repo, publisher=pub)
    svc = ConversationService(build_graph(deps, InMemorySaver()), pub, capabilities=store)
    assert svc.handle(topics.PLATFORM_CAPABILITY, encode(make_capability(observed_minutes=2))) == "capability"
    assert svc.handle(topics.PLATFORM_CAPABILITY, encode(make_capability(observed_minutes=1))) == "capability_stale"


def test_rate_budget_zero_blocks_send(r):
    outcome, sent = run_to_dispatch(r, make_capability(closes_in_minutes=30, rate_budget_left=0))
    assert outcome == "rate_limited" and sent == []


def test_rate_budget_unknown_or_positive_sends(r):
    outcome, sent = run_to_dispatch(r, make_capability(rate_budget_left=2))
    assert outcome == "sent" and len(sent) == 1
    import fakeredis
    r2 = fakeredis.FakeRedis(server=fakeredis.FakeServer(), decode_responses=True)
    outcome, sent = run_to_dispatch(r2, make_capability(rate_budget_left=None))
    assert outcome == "sent" and len(sent) == 1
