import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.agent.graph import AgentDeps, build_graph, handle_inbound
from app.modules.agent.personas import DEFAULT_PERSONA, PERSONAS, SAFETY_RULES, persona_prompt
from app.modules.agent.ports import RecordingPublisher
from app.modules.agent.prompts import PERSONA_DEFAULT
from app.modules.agent.stores import RedisPersonaStore
from app.schemas import EngagementState as S, topics

from factories import T0, make_msg
from test_graph import FakeDrafter


def test_default_persona_text_is_unchanged():
    assert DEFAULT_PERSONA == "default"
    assert persona_prompt("default") == PERSONA_DEFAULT
    assert PERSONA_DEFAULT.startswith("You are chatting as an ordinary person in Tamil Nadu")


def test_every_persona_keeps_the_safety_rules():
    assert set(PERSONAS) == {"default", "student", "homemaker", "retiree", "shopkeeper"}
    for pid, persona in PERSONAS.items():
        prompt = persona_prompt(pid)
        assert SAFETY_RULES in prompt and prompt.startswith(persona.sketch)
        assert persona.label


def test_unknown_persona_raises():
    with pytest.raises(KeyError):
        persona_prompt("pirate")


def test_store_default_set_and_reject(r):
    store = RedisPersonaStore(r)
    assert store.get("eng_1") == "default"
    store.set("eng_1", "retiree")
    assert store.get("eng_1") == "retiree"
    with pytest.raises(ValueError):
        store.set("eng_1", "pirate")
    assert store.get("eng_1") == "retiree"


@pytest.fixture
def penv(r):
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    pub = RecordingPublisher()
    drafter = FakeDrafter()
    personas = RedisPersonaStore(r)
    deps = AgentDeps(drafter=drafter, engagements=repo, publisher=pub, clock=lambda: T0,
                     personas=personas)
    return build_graph(deps, InMemorySaver()), pub, drafter, personas


def drafts(pub):
    return [m for t, m in pub.sent if t == topics.DRAFT_PENDING]


def test_draft_uses_engagement_persona_and_records_it(penv):
    graph, pub, drafter, personas = penv
    personas.set("eng_1", "student")
    handle_inbound(graph, make_msg("msg_1", "Part time job iruku"))
    assert drafter.personas == ["student"]
    assert drafts(pub)[-1].persona == "student"


def test_conversation_keeps_its_persona_after_a_change(penv):
    graph, pub, drafter, personas = penv
    personas.set("eng_1", "student")
    handle_inbound(graph, make_msg("msg_1", "hi"))
    personas.set("eng_1", "retiree")
    handle_inbound(graph, make_msg("msg_2", "reply pannunga"))            # same conversation
    handle_inbound(graph, make_msg("msg_3", "hello", conversation_id="conv_2"))
    assert drafter.personas == ["student", "student", "retiree"]
    assert [d.persona for d in drafts(pub)] == ["student", "student", "retiree"]


def test_without_a_persona_store_drafts_carry_no_persona():
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    pub, drafter = RecordingPublisher(), FakeDrafter()
    graph = build_graph(AgentDeps(drafter=drafter, engagements=repo, publisher=pub,
                                  clock=lambda: T0), InMemorySaver())
    handle_inbound(graph, make_msg("msg_1", "hi"))
    assert drafter.personas == [None] and drafts(pub)[-1].persona is None
