"""The sending contract every connector follows (TEAMWORK.md, Module 1)."""

import pytest

from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.connectors.outbox import Outbox, SendFailed
from app.schemas import DeliveryReceipt, EngagementState, decode, encode, topics
from factories import T0, make_outbound


class Platform:
    def __init__(self):
        self.sent, self.fail = [], None

    def __call__(self, request):
        if self.fail:
            raise self.fail
        self.sent.append(request.text)


@pytest.fixture
def platform():
    return Platform()


def make_outbox(r, repo, platform, known=("conv_1",)):
    return Outbox(r, repo, "simulator", send=platform, knows=lambda c: c in known, clock=lambda: T0)


def receipts(r):
    return [(x.request_id, x.status, x.reason) for x in
            (decode(f, DeliveryReceipt) for _, f in r.xrange(topics.MSG_DELIVERY))]


def deliver(outbox, **changes):
    request = make_outbound().model_copy(update=changes)
    return outbox.handle(topics.MSG_OUTBOUND_REQUEST, encode(request))


def test_approved_reply_is_sent_and_reported(r, repo, platform):
    deliver(make_outbox(r, repo, platform))
    assert platform.sent == ["Enna velai sis?"]
    assert receipts(r) == [("req_1", "sent", None)]


def test_another_platforms_request_is_left_alone(r, repo, platform):
    deliver(make_outbox(r, repo, platform), platform="telegram")
    assert platform.sent == [] and receipts(r) == []


def test_repeat_is_reported_again_but_not_sent_again(r, repo, platform):
    deliver(make_outbox(r, repo, platform))
    deliver(make_outbox(r, repo, platform))  # a new process after a restart
    assert len(platform.sent) == 1
    assert receipts(r) == [("req_1", "sent", None)] * 2


def test_crash_while_sending_is_never_retried(r, repo, platform):
    platform.fail = RuntimeError("process died")
    with pytest.raises(RuntimeError):
        deliver(make_outbox(r, repo, platform))
    platform.fail = None
    deliver(make_outbox(r, repo, platform))
    assert platform.sent == []
    assert receipts(r) == [("req_1", "failed", "send_unconfirmed")]


@pytest.mark.parametrize("changes, reason", [
    ({"policy_verdict": "hold"}, "policy_hold"),
    ({"text": "see www.example.com"}, "contains_link"),
    ({"conversation_id": "stranger"}, "unknown_conversation"),
    ({"engagement_id": "eng_missing"}, "unknown_engagement"),
    ({"origin": "human_manual"}, "engagement_active"),
])
def test_guard_refuses(r, repo, platform, changes, reason):
    deliver(make_outbox(r, repo, platform), **changes)
    assert platform.sent == []
    assert receipts(r) == [("req_1", "rejected_by_guard", reason)]


@pytest.mark.parametrize("state, origin, sent", [
    (EngagementState.PAUSED, "ai_approved", False),
    (EngagementState.TAKEN_OVER, "ai_approved", False),
    (EngagementState.TAKEN_OVER, "human_manual", True),
    (EngagementState.TERMINATED, "human_manual", False),
])
def test_engagement_state_decides_who_may_send(r, platform, state, origin, sent):
    repo = InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", state)])
    deliver(make_outbox(r, repo, platform), origin=origin)
    assert bool(platform.sent) is sent


def test_error_text_carries_the_platforms_own_words():
    assert str(SendFailed("platform_refused", "Unauthorized")) == "platform_refused: Unauthorized"
    assert str(SendFailed("captcha")) == "captcha"


def test_platform_failure_carries_its_reason(r, repo, platform):
    platform.fail = SendFailed("captcha")
    deliver(make_outbox(r, repo, platform))
    assert receipts(r) == [("req_1", "failed", "captcha")]
