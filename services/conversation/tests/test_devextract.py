from fastapi.testclient import TestClient

from thoondil_contracts import IndicatorsExtracted, decode, sha256_hex, topics
from thoondil_conversation.cli import build_dev
from thoondil_conversation.devextract import extract
from thoondil_conversation.drafter import STUB_OPENER, STUB_SLOT_REPLIES

from factories import make_msg

SAMPLE = ("Sis task complete aana 150 rs. Pay 500 to quickdeals@okaxis, "
          "call 9876543210 or wa.me/919876543210, join at growfast.test/join")


def found(ev):
    return {(i.type, i.value) for i in ev.indicators}


def test_extracts_upi_phone_and_links():
    msg = make_msg("msg_1", SAMPLE)
    ev = extract(msg)
    assert found(ev) == {
        ("upi_id", "quickdeals@okaxis"),
        ("phone", "9876543210"),
        ("whatsapp_link", "wa.me/919876543210"),
        ("url", "growfast.test/join"),
    }
    for ind in ev.indicators:
        assert ind.detector == f"dev-stub.{ind.type}" and ind.pass_ == "detectors"
        assert ind.cls == "observed" and ind.source_sha256 == sha256_hex(SAMPLE)
        assert SAMPLE[ind.span[0]:ind.span[1]] == ind.value
    assert ev.message_id == "msg_1" and ev.conversation_id == "conv_1"


def test_indicator_ids_are_stable_for_redelivery():
    msg = make_msg("msg_1", SAMPLE)
    assert [i.indicator_id for i in extract(msg).indicators] == [
        i.indicator_id for i in extract(msg).indicators]


def test_email_not_taken_as_upi():
    ev = extract(make_msg("msg_1", "mail me at raj.kumar@growfast.com"))
    assert found(ev) == {("email", "raj.kumar@growfast.com")}


def test_telegram_link():
    assert found(extract(make_msg("msg_1", "join t.me/growfast_vip now"))) == {
        ("telegram_link", "t.me/growfast_vip")}


def test_nothing_found_returns_none():
    assert extract(make_msg("msg_1", "Hi sis, job iruku")) is None


def test_unassigned_returns_none():
    assert extract(make_msg("msg_1", SAMPLE, case_ref=None, engagement_id=None)) is None


def test_dev_wiring_fills_ledger_and_steers_stub():
    app, agent, extractor = build_dev(seed=False)
    client = TestClient(app)

    def say(text):
        client.post("/api/simulate/inbound",
                    json={"conversation_id": "conv_x", "engagement_id": "eng_demo", "text": text})
        extractor.run_once()
        agent.run_once()
        [draft] = client.get("/api/drafts/pending").json()
        return draft["text"]

    assert say("Pay 500 to quickdeals@okaxis") == STUB_OPENER
    r = app.state.redis
    [(_, fields)] = r.xrange(topics.INDICATORS_EXTRACTED)
    assert decode(fields, IndicatorsExtracted).indicators[0].detector == "dev-stub.upi_id"
    # payment is known now, so the stub asks for the next missing slot
    assert say("hello?") == STUB_SLOT_REPLIES["alternate_contact"]
