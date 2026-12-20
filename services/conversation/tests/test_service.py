import pytest
from langgraph.checkpoint.memory import InMemorySaver

from thoondil_contracts import DraftOutcome, DraftPending, EngagementState as S, encode, topics
from thoondil_conversation.drafter import StubDrafter
from thoondil_conversation.engagements import EngagementRow, InMemoryEngagementRepo
from thoondil_conversation.graph import AgentDeps, build_graph, request_id_for
from thoondil_conversation.ports import RecordingPublisher
from thoondil_conversation.service import ConversationService

from factories import T0, make_decision, make_msg


@pytest.fixture
def svc():
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    pub = RecordingPublisher()
    deps = AgentDeps(drafter=StubDrafter(), engagements=repo, publisher=pub, clock=lambda: T0)
    return ConversationService(build_graph(deps, InMemorySaver()), pub, clock=lambda: T0), pub


def published(pub, topic):
    return [m for t, m in pub.sent if t == topic]


def inbound(svc, msg_id, text="Hi sis"):
    return svc.handle(topics.MSG_INBOUND, encode(make_msg(msg_id, text)))


def decide(svc, draft_id, action="approve", officer="OFC-3"):
    return svc.handle(topics.DRAFT_DECISION, encode(make_decision(draft_id, "conv_1", action, officer)))


def test_inbound_routed(svc):
    service, pub = svc
    assert inbound(service, "msg_1") == "awaiting_approval"
    assert len(published(pub, topics.DRAFT_PENDING)) == 1


def test_decision_outcome_published_for_every_decision(svc):
    service, pub = svc
    inbound(service, "msg_1")
    [d1] = published(pub, topics.DRAFT_PENDING)
    assert decide(service, d1.draft_id) == "sent"
    inbound(service, "msg_2")
    d2 = published(pub, topics.DRAFT_PENDING)[-1]
    assert decide(service, d2.draft_id, action="reject") == "rejected"
    assert decide(service, "drf_gone") == "stale_decision"

    outcomes = published(pub, topics.DRAFT_OUTCOME)
    assert all(isinstance(o, DraftOutcome) for o in outcomes)
    assert [(o.draft_id, o.outcome) for o in outcomes] == [
        (d1.draft_id, "sent"), (d2.draft_id, "rejected"), ("drf_gone", "stale_decision")]
    assert outcomes[0].request_id == request_id_for(d1.draft_id)
    assert outcomes[1].request_id is None and outcomes[1].officer_id == "OFC-3"
    assert all(o.at == T0 for o in outcomes)


def test_streams_depend_on_stores(svc):
    service, pub = svc
    assert service.streams == (topics.MSG_INBOUND, topics.DRAFT_DECISION)
    graph = service.graph
    with_ledger = ConversationService(graph, pub, ledger=object())
    assert topics.INDICATORS_EXTRACTED in with_ledger.streams
    assert topics.PLATFORM_CAPABILITY not in with_ledger.streams
    both = ConversationService(graph, pub, ledger=object(), capabilities=object())
    # store updates are read before inbound messages in a batch, so a draft sees them
    assert both.streams == (topics.INDICATORS_EXTRACTED, topics.PLATFORM_CAPABILITY,
                            topics.MSG_INBOUND, topics.DRAFT_DECISION)


def test_bad_payload_raises_contract_error(svc):
    from thoondil_contracts import ContractError

    service, _ = svc
    with pytest.raises(ContractError):
        service.handle(topics.MSG_INBOUND, {"payload": "not json"})


def test_request_id_for():
    assert request_id_for("drf_01ABC") == "req_01ABC"


def test_redelivered_decision_after_send_reports_sent_not_stale(svc):
    # The reply went out but publishing draft.outcome failed (Redis blip), so the
    # decision is redelivered. The officer must see "sent", not "replaced".
    import redis

    service, pub = svc
    inbound(service, "msg_1")
    [d] = published(pub, topics.DRAFT_PENDING)
    real = pub.publish

    def flaky(topic, model):
        if topic == topics.DRAFT_OUTCOME:
            raise redis.ConnectionError("blip")
        return real(topic, model)

    pub.publish = flaky
    with pytest.raises(redis.ConnectionError):
        decide(service, d.draft_id)
    pub.publish = real
    assert decide(service, d.draft_id) == "sent"
    assert len(published(pub, topics.MSG_OUTBOUND_REQUEST)) == 1  # not sent twice
    [o] = published(pub, topics.DRAFT_OUTCOME)
    assert o.outcome == "sent" and o.request_id == request_id_for(d.draft_id)
