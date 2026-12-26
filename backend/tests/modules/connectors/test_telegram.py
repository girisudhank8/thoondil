"""Telegram connector: updates in, approved replies out, over a fake Bot API."""

import json

import httpx
import pytest

from app.models.engagement import EngagementRow
from app.modules.connectors.outbox import SendFailed
from app.modules.connectors.telegram import BotApi, TelegramConnector
from app.schemas import EngagementState, NormalizedMessage, decode, sha256_hex, topics
from factories import T0, make_outbound

ROW = EngagementRow("eng_1", "TNCCPS/2026/0001", EngagementState.ACTIVE, platform="telegram")


def update(update_id=1, message_id=7, text="Pay quickdeals@okaxis or see t.me/vip", chat_type="private", **message):
    return {"update_id": update_id, "message": {
        "message_id": message_id, "date": 1766570400, "chat": {"id": 555, "type": chat_type},
        "from": {"id": 555, "is_bot": False, "first_name": "HR", "last_name": "Priya", "username": "hrpriya"},
        "text": text, **message}}


class FakeTelegram:
    def __init__(self):
        self.updates, self.calls, self.replies = [], [], []

    def __call__(self, request):
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content or b"{}")
        self.calls.append((method, body))
        if self.replies:
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        result = {"getMe": {"id": 99, "username": "bot"}, "sendMessage": {"message_id": 8},
                  "getUpdates": [u for u in self.updates if u["update_id"] >= body.get("offset", 0)]}[method]
        return httpx.Response(200, json={"ok": True, "result": result})


@pytest.fixture
def tg():
    return FakeTelegram()


@pytest.fixture
def connector(r, tg):
    api = BotApi("TOKEN", httpx.Client(transport=httpx.MockTransport(tg)), sleep=lambda s: None)
    return TelegramConnector(r, api, ROW, clock=lambda: T0)


def inbound(r):
    return [decode(f, NormalizedMessage) for _, f in r.xrange(topics.MSG_INBOUND)]


def test_message_becomes_a_normalized_message(r, tg, connector):
    tg.updates = [update()]
    connector.poll()
    [msg] = inbound(r)
    assert (msg.platform, msg.direction, msg.author_role) == ("telegram", "inbound", "suspect")
    assert (msg.engagement_id, msg.case_ref) == ("eng_1", "TNCCPS/2026/0001")
    assert msg.text == "Pay quickdeals@okaxis or see t.me/vip"
    assert msg.links == ["t.me/vip"]
    assert (msg.sender.handle, msg.sender.display_name) == ("hrpriya", "HR Priya")
    assert msg.simulated is False


def test_raw_update_is_kept_and_matches_its_hash(r, tg, connector):
    tg.updates = [update()]
    connector.poll()
    [msg] = inbound(r)
    assert sha256_hex(r.hget("raw:telegram", msg.message_id)) == msg.raw_sha256


def test_repeated_update_keeps_the_same_ids(r, tg, connector):
    tg.updates = [update()]
    connector.poll()
    TelegramConnector(r, connector.api, ROW, clock=lambda: T0).poll()  # restart before Telegram was told
    first, again = inbound(r)
    assert (first.message_id, first.conversation_id) == (again.message_id, again.conversation_id)


def test_updates_are_acknowledged_after_publishing(tg, connector):
    tg.updates = [update(update_id=41)]
    connector.poll()
    connector.poll()
    assert [b.get("offset") for m, b in tg.calls if m == "getUpdates"] == [0, 42]


@pytest.mark.parametrize("ignored", [update(chat_type="group"), update(text="/start"),
                                     update(text="/start job1"), {"update_id": 1}])
def test_groups_start_button_and_other_updates_are_ignored(r, tg, connector, ignored):
    tg.updates = [ignored]
    connector.poll()
    assert inbound(r) == []


def test_one_odd_update_does_not_stop_the_next_message(r, tg, connector):
    tg.updates = [update(update_id=1, message_id=7, date=None), update(update_id=2, message_id=8)]
    connector.poll()
    assert [m.platform_message_id for m in inbound(r)] == ["8"]
    assert r.hexists("raw:telegram", "msg_tg_99_555_7")  # the odd one is still kept as received


def test_reply_goes_to_the_chat_the_suspect_started(r, tg, connector):
    tg.updates = [update()]
    connector.poll()
    conversation = inbound(r)[0].conversation_id
    assert connector.knows(conversation) and not connector.knows("tg_99_1")
    connector.send(make_outbound(conversation_id=conversation))
    method, body = tg.calls[-1]
    assert (method, body["chat_id"], body["text"]) == ("sendMessage", 555, "Enna velai sis?")


def test_rate_limit_waits_then_sends(r, tg, connector):
    tg.updates = [update()]
    connector.poll()
    tg.replies = [httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 1}})]
    connector.send(make_outbound(conversation_id=inbound(r)[0].conversation_id))
    assert [m for m, _ in tg.calls][-2:] == ["sendMessage", "sendMessage"]


@pytest.mark.parametrize("error", [httpx.ConnectError("no route"), httpx.ConnectTimeout("no answer")])
def test_reply_that_never_left_is_tried_again(r, tg, connector, error):
    tg.updates = [update()]
    connector.poll()
    tg.replies = [error]
    connector.send(make_outbound(conversation_id=inbound(r)[0].conversation_id))
    assert [m for m, _ in tg.calls][-2:] == ["sendMessage", "sendMessage"]


@pytest.mark.parametrize("reply, reason", [
    (httpx.Response(403, json={"ok": False, "description": "Forbidden: bot was blocked by the user"}), "platform_refused"),
    (httpx.ReadTimeout("slow"), "send_unconfirmed"),
])
def test_failures_are_reported_and_never_leak_the_token(r, tg, connector, reply, reason):
    tg.updates = [update()]
    connector.poll()
    tg.replies = [reply]
    with pytest.raises(SendFailed) as err:
        connector.send(make_outbound(conversation_id=inbound(r)[0].conversation_id))
    assert err.value.reason == reason
    assert "TOKEN" not in f"{err.value} {err.value.detail}"
