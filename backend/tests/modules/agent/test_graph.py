import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.schemas import DraftPending, EngagementState as S, OutboundRequest, topics
from app.modules.agent.drafter import DrafterError
from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.agent.graph import AgentDeps, build_graph, handle_decision, handle_inbound
from app.modules.agent.ports import RecordingPublisher

from factories import T0, make_decision, make_msg


class FakeDrafter:
    model_name = "fake"

    def __init__(self, replies=None, error=None):
        self.replies = list(replies or ["Enna velai sis?", "Evlo pay pannanum?", "Sari"])
        self.error = error
        self.calls = []
        self.missing = []
        self.personas = []
        self.plans = []

    def draft(self, turns, missing=None, persona=None, plan=None):
        self.calls.append([dict(t) for t in turns])
        self.personas.append(persona)
        self.plans.append(plan)
        self.missing.append(None if missing is None else list(missing))
        if self.error:
            raise self.error
        return self.replies[(len(self.calls) - 1) % len(self.replies)]

    def check_ready(self):
        return None


@pytest.fixture
def env():
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    pub = RecordingPublisher()
    drafter = FakeDrafter()
    deps = AgentDeps(drafter=drafter, engagements=repo, publisher=pub, clock=lambda: T0)
    graph = build_graph(deps, InMemorySaver())
    return graph, pub, drafter, repo


def published(pub, topic):
    return [m for t, m in pub.sent if t == topic]


def decide(draft, action="approve", officer="OFC-7", **kw):
    return make_decision(draft.draft_id, draft.conversation_id, action, officer, **kw)


def test_inbound_produces_pending_draft_and_no_send(env):
    graph, pub, _, _ = env
    assert handle_inbound(graph, make_msg("msg_1", "Hi sis, job iruku")) == "awaiting_approval"
    assert [t for t, _ in pub.sent] == [topics.DRAFT_PENDING]
    [draft] = published(pub, topics.DRAFT_PENDING)
    assert isinstance(draft, DraftPending)
    assert draft.in_reply_to_message_id == "msg_1" and draft.model == "fake"
    assert draft.policy_verdict == "send" and draft.text == "Enna velai sis?"


def test_approve_publishes_outbound_request(env):
    graph, pub, _, _ = env
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [d] = published(pub, topics.DRAFT_PENDING)
    assert handle_decision(graph, decide(d, officer="OFC-7")) == "sent"
    [req] = published(pub, topics.MSG_OUTBOUND_REQUEST)
    assert isinstance(req, OutboundRequest)
    assert req.approved_by == "OFC-7" and req.text == d.text
    assert req.decision_trace_id == d.draft_id and req.policy_verdict == "send"
    assert req.origin == "ai_approved" and req.engagement_id == "eng_1" and req.not_before == T0
    assert req.platform == "simulator"


def test_edit_sends_officer_text(env):
    graph, pub, _, _ = env
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [d] = published(pub, topics.DRAFT_PENDING)
    assert handle_decision(graph, decide(d, "edit", edited_text="Yaaru neenga?")) == "sent"
    [req] = published(pub, topics.MSG_OUTBOUND_REQUEST)
    assert req.text == "Yaaru neenga?"


def test_reject_sends_nothing(env):
    graph, pub, _, _ = env
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [d] = published(pub, topics.DRAFT_PENDING)
    assert handle_decision(graph, decide(d, "reject")) == "rejected"
    assert published(pub, topics.MSG_OUTBOUND_REQUEST) == []


def test_edit_adding_link_is_blocked(env):
    graph, pub, _, _ = env
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [d] = published(pub, topics.DRAFT_PENDING)
    assert handle_decision(graph, decide(d, "edit", edited_text="see wa.me/9198")) == "blocked_by_policy"
    assert published(pub, topics.MSG_OUTBOUND_REQUEST) == []


def test_blocked_draft_is_still_shown_but_plain_approve_sends_nothing(env):
    graph, pub, drafter, _ = env
    drafter.replies = ["click https://x.com"]
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [d] = published(pub, topics.DRAFT_PENDING)
    assert d.policy_verdict == "block" and d.policy_reasons == ["contains_link"]
    assert handle_decision(graph, decide(d)) == "blocked_by_policy"
    assert published(pub, topics.MSG_OUTBOUND_REQUEST) == []


def test_paused_engagement_skips_draft_but_keeps_turn(env):
    graph, pub, drafter, repo = env
    repo.set_state("eng_1", S.PAUSED)
    assert handle_inbound(graph, make_msg("msg_1", "first")) == "skipped_inactive"
    assert pub.sent == [] and drafter.calls == []
    repo.set_state("eng_1", S.ACTIVE)
    assert handle_inbound(graph, make_msg("msg_2", "second")) == "awaiting_approval"
    assert [t["text"] for t in drafter.calls[0]] == ["first", "second"]


def test_unknown_engagement_skips_draft(env):
    graph, pub, _, _ = env
    assert handle_inbound(graph, make_msg("msg_1", engagement_id="eng_unknown")) == "skipped_inactive"
    assert pub.sent == []


def test_unassigned_and_non_suspect_ignored(env):
    graph, pub, drafter, _ = env
    assert handle_inbound(graph, make_msg("msg_1", engagement_id=None)) == "ignored_unassigned"
    assert handle_inbound(graph, make_msg("msg_2", case_ref=None)) == "ignored_unassigned"
    assert handle_inbound(graph, make_msg("msg_3", author_role="system")) == "ignored"
    assert handle_inbound(graph, make_msg("msg_4", direction="outbound", author_role="ai")) == "ignored"
    assert pub.sent == [] and drafter.calls == []


def test_duplicate_inbound_keeps_pending_draft(env):
    graph, pub, drafter, _ = env
    msg = make_msg("msg_1", "hi")
    assert handle_inbound(graph, msg) == "awaiting_approval"
    assert handle_inbound(graph, msg) == "duplicate"
    assert len(drafter.calls) == 1 and len(published(pub, topics.DRAFT_PENDING)) == 1
    [d] = published(pub, topics.DRAFT_PENDING)
    assert handle_decision(graph, decide(d)) == "sent"


def test_new_inbound_supersedes_pending_draft(env):
    graph, pub, drafter, _ = env
    handle_inbound(graph, make_msg("msg_1", "first"))
    handle_inbound(graph, make_msg("msg_2", "second"))
    d1, d2 = published(pub, topics.DRAFT_PENDING)
    assert [t["text"] for t in drafter.calls[1]] == ["first", "second"]
    assert handle_decision(graph, decide(d1)) == "stale_decision"
    assert published(pub, topics.MSG_OUTBOUND_REQUEST) == []
    assert handle_decision(graph, decide(d2)) == "sent"
    [req] = published(pub, topics.MSG_OUTBOUND_REQUEST)
    assert req.decision_trace_id == d2.draft_id


def test_decision_twice_sends_once(env):
    graph, pub, _, _ = env
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [d] = published(pub, topics.DRAFT_PENDING)
    assert handle_decision(graph, decide(d)) == "sent"
    # the identical decision again is a redelivery: report what happened, send nothing
    assert handle_decision(graph, decide(d)) == "sent"
    # a different decision on an already-dispatched draft is stale
    assert handle_decision(graph, decide(d, action="reject", officer="OFC-9")) == "stale_decision"
    assert len(published(pub, topics.MSG_OUTBOUND_REQUEST)) == 1


def test_decision_for_unknown_conversation_is_stale(env):
    graph, _, _, _ = env
    assert handle_decision(graph, make_decision("drf_x", "conv_nobody")) == "stale_decision"


def test_approve_after_pause_sends_nothing(env):
    graph, pub, _, repo = env
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [d] = published(pub, topics.DRAFT_PENDING)
    repo.set_state("eng_1", S.PAUSED)
    assert handle_decision(graph, decide(d)) == "engagement_inactive_at_dispatch"
    assert published(pub, topics.MSG_OUTBOUND_REQUEST) == []


def test_ai_turn_in_history_after_send(env):
    graph, pub, drafter, _ = env
    handle_inbound(graph, make_msg("msg_1", "first"))
    [d] = published(pub, topics.DRAFT_PENDING)
    handle_decision(graph, decide(d, "edit", edited_text="Yaaru neenga?"))
    handle_inbound(graph, make_msg("msg_2", "second"))
    roles = [(t["role"], t["text"]) for t in drafter.calls[1]]
    assert roles == [("suspect", "first"), ("ai", "Yaaru neenga?"), ("suspect", "second")]


def test_drafter_error_propagates_and_publishes_nothing(env):
    graph, pub, drafter, _ = env
    drafter.error = DrafterError("ollama down")
    with pytest.raises(DrafterError):
        handle_inbound(graph, make_msg("msg_1", "hi"))
    assert pub.sent == []


def test_redelivery_after_drafter_error_retries_the_draft(env):
    graph, pub, drafter, _ = env
    msg = make_msg("msg_1", "hi")
    drafter.error = DrafterError("ollama down")
    with pytest.raises(DrafterError):
        handle_inbound(graph, msg)
    drafter.error = None
    assert handle_inbound(graph, msg) == "awaiting_approval"
    assert len(published(pub, topics.DRAFT_PENDING)) == 1
    assert [t["text"] for t in drafter.calls[-1]] == ["hi"]


def test_dispatch_failure_is_retried_not_dropped(env):
    import redis

    graph, pub, _, _ = env
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [d] = published(pub, topics.DRAFT_PENDING)
    real_publish = pub.publish
    calls = {"n": 0}

    def flaky(topic, model):
        if topic == topics.MSG_OUTBOUND_REQUEST and calls["n"] == 0:
            calls["n"] += 1
            raise redis.ConnectionError("redis blip")
        return real_publish(topic, model)

    pub.publish = flaky
    with pytest.raises(redis.ConnectionError):
        handle_decision(graph, decide(d))
    assert handle_decision(graph, decide(d)) == "sent"  # redelivered decision resumes dispatch
    [req] = published(pub, topics.MSG_OUTBOUND_REQUEST)
    assert req.approved_by == "OFC-7"


def test_request_id_is_derived_from_draft_id(env):
    # A retried dispatch reuses the same request_id, so Module 1's guard drops a duplicate send.
    graph, pub, _, _ = env
    handle_inbound(graph, make_msg("msg_1", "hi"))
    [d] = published(pub, topics.DRAFT_PENDING)
    handle_decision(graph, decide(d))
    [req] = published(pub, topics.MSG_OUTBOUND_REQUEST)
    assert req.request_id == "req_" + d.draft_id.removeprefix("drf_")


class StaticLedger:
    def __init__(self, missing):
        self._missing = missing

    def missing(self, conversation_id):
        return list(self._missing)


def test_draft_receives_missing_slots_from_ledger():
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)])
    drafter = FakeDrafter()
    deps = AgentDeps(drafter=drafter, engagements=repo, publisher=RecordingPublisher(),
                     clock=lambda: T0, ledger=StaticLedger(["operator_names"]))
    graph = build_graph(deps, InMemorySaver())
    handle_inbound(graph, make_msg("msg_1", "hi"))
    assert drafter.missing == [["operator_names"]]


def test_draft_without_ledger_passes_none(env):
    graph, _, drafter, _ = env
    handle_inbound(graph, make_msg("msg_1", "hi"))
    assert drafter.missing == [None]
