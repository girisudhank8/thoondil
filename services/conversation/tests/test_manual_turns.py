from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from thoondil_contracts import EngagementState as S, encode, topics
from thoondil_conversation.cli import build_dev
from thoondil_conversation.engagements import EngagementRow, InMemoryEngagementRepo
from thoondil_conversation.graph import AgentDeps, build_graph, handle_inbound
from thoondil_conversation.ports import RecordingPublisher
from thoondil_conversation.service import ConversationService
from thoondil_conversation.stores import RedisManualTurnStore

from factories import make_msg, make_outbound
from test_graph import FakeDrafter


def manual(request_id="req_m1", minutes=1, text="Naan dhaan pesuren", cid="conv_1"):
    return make_outbound(request_id, conversation_id=cid, text=text, minutes=minutes,
                         approved_by="OFC-4").model_copy(
        update={"origin": "human_manual", "decision_trace_id": None})


def test_manual_turn_store_dedupes(r):
    store = RedisManualTurnStore(r)
    assert store.add(manual()) is True
    assert store.add(manual()) is False
    assert store.turns("conv_1") == [
        {"role": "investigator", "text": "Naan dhaan pesuren", "message_id": "req_m1"}]
    assert store.turns("conv_other") == []


def test_manual_turns_sorted(r):
    store = RedisManualTurnStore(r)
    store.add(manual("req_b", minutes=5, text="second"))
    store.add(manual("req_a", minutes=2, text="first"))
    assert [t["text"] for t in store.turns("conv_1")] == ["first", "second"]


def service(r, drafter=None):
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    pub = RecordingPublisher()
    store = RedisManualTurnStore(r)
    deps = AgentDeps(drafter=drafter or FakeDrafter(), engagements=repo, publisher=pub, manual=store)
    graph = build_graph(deps, InMemorySaver())
    return ConversationService(graph, pub, manual=store), store


def test_service_ignores_own_ai_requests(r):
    svc, store = service(r)
    assert topics.MSG_OUTBOUND_REQUEST in svc.streams
    assert svc.streams.index(topics.MSG_OUTBOUND_REQUEST) < svc.streams.index(topics.MSG_INBOUND)
    assert svc.handle(topics.MSG_OUTBOUND_REQUEST, encode(make_outbound("req_ai"))) == "ignored_own"
    assert svc.handle(topics.MSG_OUTBOUND_REQUEST, encode(manual())) == "manual_turn"
    assert svc.handle(topics.MSG_OUTBOUND_REQUEST, encode(manual())) == "manual_turn_dup"
    assert [t["message_id"] for t in store.turns("conv_1")] == ["req_m1"]


def test_next_draft_sees_officer_turns(r):
    drafter = FakeDrafter()
    svc, _ = service(r, drafter)
    handle_inbound(svc.graph, make_msg("msg_1", "hi"))
    svc.handle(topics.MSG_OUTBOUND_REQUEST, encode(manual()))
    handle_inbound(svc.graph, make_msg("msg_2", "ok sis"))
    roles = [(t["role"], t["message_id"]) for t in drafter.calls[-1]]
    assert roles == [("suspect", "msg_1"), ("investigator", "req_m1"), ("suspect", "msg_2")]
    handle_inbound(svc.graph, make_msg("msg_3", "again"))
    assert [t["message_id"] for t in drafter.calls[-1]].count("req_m1") == 1


def test_dev_takeover_then_resume_keeps_history():
    app, agent, extractor = build_dev(seed=False)
    client = TestClient(app)

    def simulate(text):
        client.post("/api/simulate/inbound",
                    json={"conversation_id": "conv_x", "engagement_id": "eng_demo", "text": text})
        extractor.run_once()
        agent.run_once()

    def control(cmd):
        assert client.post("/api/engagements/eng_demo/control",
                           json={"command": cmd, "officer_id": "OFC-1"}).status_code == 200

    simulate("Hi sis")
    control("takeover")
    assert client.post("/api/conversations/conv_x/reply",
                       json={"officer_id": "OFC-1", "text": "Yaar neenga?"}).status_code == 202
    agent.run_once()
    control("resume")
    simulate("Naan HR from GrowFast")
    snapshot = agent_graph(app, agent).get_state({"configurable": {"thread_id": "conv_x"}})
    assert [t["text"] for t in snapshot.values["turns"]] == [
        "Hi sis", "Yaar neenga?", "Naan HR from GrowFast"]


def agent_graph(app, agent):
    return app.state.agent_service.graph
