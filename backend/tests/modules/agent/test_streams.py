from app.schemas import DraftPending, topics
from app.modules.agent.views import classify_drafts, entry_key, read_topic

from factories import make_decision, make_draft, make_msg, xadd


def test_entry_key_numeric_ordering():
    assert entry_key("10-1") > entry_key("9-5")
    assert entry_key("9-10") > entry_key("9-9")


def test_classify_pending_decided_superseded_by_draft_and_by_inbound():
    # Entry IDs are only ordered within one stream, so drafts are compared with
    # drafts, and inbound with inbound (via the message each draft replies to).
    drafts = [
        ("5-0", make_draft("drf_a1", "conv_a", in_reply_to_message_id="msg_a0")),
        ("8-0", make_draft("drf_a2", "conv_a", in_reply_to_message_id="msg_a0")),  # supersedes a1
        ("6-0", make_draft("drf_b", "conv_b", in_reply_to_message_id="msg_b1")),
        ("7-0", make_draft("drf_c", "conv_c", in_reply_to_message_id="msg_c1")),
        ("9-5", make_draft("drf_d", "conv_d", in_reply_to_message_id="msg_d1")),
        ("9-6", make_draft("drf_e", "conv_e", in_reply_to_message_id="msg_e1")),
    ]
    inbound = [
        ("1-0", make_msg("msg_a0", conversation_id="conv_a")),
        ("2-0", make_msg("msg_b1", conversation_id="conv_b")),
        ("3-0", make_msg("msg_b2", conversation_id="conv_b")),   # after drf_b's message
        ("9-5", make_msg("msg_d1", conversation_id="conv_d")),
        ("10-1", make_msg("msg_d2", conversation_id="conv_d")),  # after msg_d1 (numeric!)
        ("10-2", make_msg("msg_e0", conversation_id="conv_x")),  # other conversation
        ("4-0", make_msg("msg_e1", conversation_id="conv_e")),
    ]
    decisions = [make_decision("drf_c", "conv_c")]
    assert classify_drafts(drafts, decisions, inbound) == {
        "drf_a1": "superseded",
        "drf_a2": "pending",
        "drf_b": "superseded",
        "drf_c": "decided",
        "drf_d": "superseded",
        "drf_e": "pending",
    }


def test_undecodable_entries_are_skipped(r):
    r.xadd(topics.DRAFT_PENDING, {"payload": "not json"})
    r.xadd(topics.DRAFT_PENDING, {"other": "x"})
    good = xadd(r, topics.DRAFT_PENDING, make_draft())
    entries = read_topic(r, topics.DRAFT_PENDING, DraftPending)
    assert [eid for eid, _ in entries] == [good]


def test_read_missing_topic_is_empty(r):
    assert read_topic(r, "no.such.topic", DraftPending) == []


def test_transcript_orders_by_time_not_cross_stream_entry_id():
    from datetime import timedelta

    from factories import T0, make_outbound
    from app.modules.agent.views import transcript

    inbound = [("100-0", make_msg("msg_1", "later suspect msg", received_at=T0 + timedelta(minutes=5)))]
    outbound = [("200-0", make_outbound("req_1", text="earlier ai reply", minutes=1))]
    items = transcript("conv_1", inbound, outbound)
    assert [i.text for i in items] == ["earlier ai reply", "later suspect msg"]


def test_classify_tolerates_reply_to_message_in_other_conversation():
    drafts = [("5-0", make_draft("drf_x", "conv_a", in_reply_to_message_id="msg_b1"))]
    inbound = [("1-0", make_msg("msg_b1", conversation_id="conv_b"))]
    assert classify_drafts(drafts, [], inbound) == {"drf_x": "pending"}


def test_cancelled_draft_is_not_pending():
    from app.modules.agent.views import classify_drafts
    from factories import make_draft

    drafts = [("1-0", make_draft("drf_1")), ("2-0", make_draft("drf_2", conversation_id="conv_2"))]
    status = classify_drafts(drafts, [], [], cancelled={"drf_1"})
    assert status == {"drf_1": "cancelled", "drf_2": "pending"}
