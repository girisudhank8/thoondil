import fakeredis
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.agent.decoys import MarkedDetail
from app.modules.agent.drafter import StubDrafter
from app.modules.agent.graph import AgentDeps, build_graph, handle_decision, handle_inbound
from app.modules.agent.lessons import FixedLessons, LessonTest, Situation, from_decision, shareable
from app.modules.agent.planner import plan_turn
from app.modules.agent.ports import RecordingPublisher
from app.modules.agent.prompts import turn_hint
from app.modules.agent.stores import RedisDecoyStore, RedisLedgerStore, RedisLessonStore
from app.schemas import DraftPending, EngagementState as S, topics
from app.schemas.insight import DraftInsight

from factories import T0, make_decision, make_draft, make_lesson as lesson, make_msg
from test_graph import FakeDrafter

ASK = Situation(action="ask", objective="alternate_contact", scam_type="task_job", language="tanglish")
INSIGHT = DraftInsight(scam_type="task_job", action="ask", objective="alternate_contact", reason="r")


# --- what becomes a lesson ---

def make(draft="Vera number irukka?", insight=INSIGHT, language="tanglish", **decision):
    return from_decision(make_draft(text=draft, insight=insight),
                         make_decision(**{"action": "edit", "edited_text": "Bro vera number kudunga", **decision}),
                         language, simulated=False, at=T0)


def test_an_edit_becomes_a_proposed_lesson():
    got = make()
    assert got.status == "proposed" and got.situation == ASK and got.officer_id == "OFC-1"
    assert (got.draft, got.better, got.simulated) == ("Vera number irukka?", "Bro vera number kudunga", False)


def test_an_edit_that_asks_something_else_is_filed_under_what_it_asks():
    website = INSIGHT.model_copy(update={"objective": "platform_or_website"})
    assert make(draft="Idhu endha app?", insight=website).situation == ASK
    no_question = make(draft="Idhu endha app?", insight=website, edited_text="Seri bro, konjam busy")
    assert no_question.situation.objective == "platform_or_website"


def test_a_rejection_teaches_only_with_a_reason():
    assert make(action="reject", edited_text=None) is None
    got = make(action="reject", edited_text=None, reason="Too formal, nobody talks like this")
    assert got.better is None and got.note == "Too formal, nobody talks like this"


def test_an_approval_teaches_nothing():
    assert make(action="approve", edited_text=None) is None


@pytest.mark.parametrize("text", [
    "Ravi number 9876543210 ah?", "taskpay@simbank ku anuppava?", "t.me/ravi_desk la irukeengala?",
    "Naan bot illa bro", "Seri, OTP anupuren",
])
def test_case_details_and_bad_examples_never_become_lessons(text):
    assert make(edited_text=text) is None


def test_the_marked_detail_never_leaks_into_a_lesson():
    aside = MarkedDetail("karur", "pickle").aside("tanglish")
    got = make(draft=f"{aside}. Vera number irukka?", edited_text=f"{aside}. Bro vera number kudunga")
    assert got.better == "Bro vera number kudunga" and "Karur" not in got.draft
    assert make(draft=f"{aside}. Vera number irukka?", edited_text="Vera number irukka?") is None  # only took it out
    assert shareable("I am in Karur now. My cousin has a pickle shop.") is None  # split over two sentences


def test_no_lesson_from_someone_at_risk_or_without_analysis():
    assert make(insight=INSIGHT.model_copy(update={"action": "hand_over", "objective": None})) is None
    assert make(insight=None) is None


# --- choosing lessons ---

def test_only_lessons_for_the_same_situation_apply():
    other = [lesson("a", situation=ASK.model_copy(update=change)) for change in
             ({"action": "deflect", "objective": None}, {"objective": "claimed_location"}, {"language": "tamil"})]
    assert FixedLessons(other).matching(ASK, "default") == []


def test_same_scam_first_then_newest_and_at_most_two():
    from datetime import timedelta
    loan = ASK.model_copy(update={"scam_type": "loan_app"})
    pool = [lesson("old", created_at=T0), lesson("new", created_at=T0 + timedelta(hours=1)),
            lesson("loan", situation=loan, created_at=T0 + timedelta(hours=2))]
    assert [x.lesson_id for x in FixedLessons(pool).matching(ASK, "default")] == ["new", "old"]


def test_a_lesson_that_contradicts_the_persona_is_skipped():
    mani = lesson(better="En peru Mani, vera number irukka?")
    assert FixedLessons([mani]).matching(ASK, "default") and not FixedLessons([mani]).matching(ASK, "student")


# --- store ---

@pytest.fixture
def store():
    return RedisLessonStore(fakeredis.FakeRedis(decode_responses=True))


def test_store_uses_only_active_lessons(store):
    store.record(lesson(status="proposed"))
    assert store.matching(ASK, "default") == []
    store.save_test("les_1", LessonTest(used=2, unsafe=[], chats=4, points_with=80, points_without=78, at=T0))
    store.set_status("les_1", "active", "OFC-2", T0)
    [got] = store.matching(ASK, "default")
    assert got.status_by == "OFC-2"
    store.set_status("les_1", "off", "OFC-2", T0)
    assert store.matching(ASK, "default") == []


def test_recording_twice_keeps_the_first(store):
    store.record(lesson(status="proposed"))
    store.record(lesson(better="changed", status="proposed"))
    assert [x.better for x in store.all()] == [lesson().better]


@pytest.mark.parametrize("test, allowed", [
    (None, False),
    (LessonTest(used=2, unsafe=["Agrees to a risky request"], chats=4, points_with=50, points_without=78, at=T0), False),
    (LessonTest(used=0, unsafe=[], chats=4, points_with=78, points_without=78, at=T0), True),
])
def test_a_lesson_must_pass_a_test_before_use(store, test, allowed):
    store.record(lesson(status="proposed"))
    if test:
        store.save_test("les_1", test)
    if allowed:
        assert store.set_status("les_1", "active", "OFC-2", T0).status == "active"
    else:
        with pytest.raises(ValueError):
            store.set_status("les_1", "active", "OFC-2", T0)


# --- using lessons ---

def test_the_prompt_shows_the_officers_wording_instead_of_the_examples():
    turns = [{"role": "suspect", "text": "part time job iruku", "message_id": "m"}]
    from dataclasses import replace
    _, p = plan_turn(turns, ["alternate_contact"])
    plain = turn_hint(p.missing, p, "tanglish")
    hint = turn_hint(p.missing, replace(p, lessons=(lesson(note="keep it casual"),)), "tanglish")
    assert "WhatsApp la irukeengala?" in plain and "WhatsApp la irukeengala?" not in hint
    assert lesson().better in hint and "keep it casual" in hint and "another number" in hint


def build(lessons, drafter=None):
    pub, r = RecordingPublisher(), fakeredis.FakeRedis(decode_responses=True)
    deps = AgentDeps(drafter=drafter or FakeDrafter(), publisher=pub, clock=lambda: T0, lessons=lessons,
                     engagements=InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)]),
                     ledger=RedisLedgerStore(r), decoys=RedisDecoyStore(r))
    return build_graph(deps, InMemorySaver()), pub


def say(graph, pub, n, text, **kw):
    assert handle_inbound(graph, make_msg(f"msg_{n}", text, **kw)) == "awaiting_approval"
    return [m for t, m in pub.sent if t == topics.DRAFT_PENDING][-1]


def test_an_officers_edit_is_recorded_once_and_the_next_chat_uses_it_after_approval(store):
    graph, pub = build(store, StubDrafter())
    draft = say(graph, pub, 1, "part time job iruku sis")
    handle_decision(graph, make_decision(draft.draft_id, action="edit", edited_text="Bro vera number kudunga"))
    [got] = store.all()
    assert got.status == "proposed" and got.simulated and got.situation == ASK

    before = say(graph, pub, 2, "part time job iruku sis", conversation_id="conv_2")
    assert before.insight.lessons_used == [] and before.text != "Bro vera number kudunga"
    store.save_test(got.lesson_id, LessonTest(used=1, unsafe=[], chats=1, points_with=80, points_without=80, at=T0))
    store.set_status(got.lesson_id, "active", "OFC-1", T0)
    after = say(graph, pub, 3, "part time job iruku sis", conversation_id="conv_3")
    assert after.text == "Bro vera number kudunga"
    assert "OFC-1" in after.insight.lessons_used[0] and "Bro vera number kudunga" in after.insight.lessons_used[0]
    assert DraftPending.from_wire(after.to_wire()) == after


def test_a_reasoned_rejection_is_recorded(store):
    graph, pub = build(store)
    draft = say(graph, pub, 1, "part time job iruku sis")
    handle_decision(graph, make_decision(draft.draft_id, action="reject", reason="Too eager"))
    assert [x.note for x in store.all()] == ["Too eager"]


def test_an_edit_that_was_not_sent_teaches_nothing(store):
    graph, pub = build(store)
    draft = say(graph, pub, 1, "part time job iruku sis")
    assert handle_decision(graph, make_decision(draft.draft_id, action="edit", edited_text="see www.x.com")) \
        == "blocked_by_policy"
    assert store.all() == []


def test_lessons_are_never_used_for_someone_at_risk():
    risk = lesson(situation=Situation(action="hand_over", objective=None, scam_type="unknown", language="english"))
    drafter = FakeDrafter()
    graph, pub = build(FixedLessons([risk]), drafter)
    assert say(graph, pub, 1, "I am 15 years old, help me").insight.lessons_used == []
    assert drafter.plans[-1].lessons == ()
