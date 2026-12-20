import pytest
from pydantic import ValidationError

from thoondil_contracts.drafts import DraftDecision, DraftPending
from thoondil_contracts.hashing import sha256_hex

from datetime import datetime, timezone

T0 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def make_draft(text="Enna velai sis?", **kw):
    base = dict(
        draft_id="drf_1",
        case_ref="TNCCPS/2026/0142",
        engagement_id="eng_1",
        conversation_id="conv_1",
        in_reply_to_message_id="msg_1",
        text=text,
        text_sha256=sha256_hex(text),
        policy_verdict="send",
        model="stub",
        created_at=T0,
    )
    base.update(kw)
    return DraftPending(**base)


def make_decision(**kw):
    base = dict(
        draft_id="drf_1", conversation_id="conv_1", action="approve",
        officer_id="OFC-1", decided_at=T0,
    )
    base.update(kw)
    return DraftDecision(**base)


def test_draft_hash_must_match_text():
    assert make_draft().policy_reasons == []
    with pytest.raises(ValidationError):
        make_draft(text_sha256=sha256_hex("something else"))


def test_edit_requires_text():
    with pytest.raises(ValidationError):
        make_decision(action="edit")
    with pytest.raises(ValidationError):
        make_decision(action="edit", edited_text="   ")
    assert make_decision(action="edit", edited_text="hmm ok").edited_text == "hmm ok"


def test_approve_forbids_edited_text():
    with pytest.raises(ValidationError):
        make_decision(action="approve", edited_text="x")
    with pytest.raises(ValidationError):
        make_decision(action="reject", edited_text="x")


def test_decision_requires_officer():
    with pytest.raises(ValidationError):
        make_decision(officer_id="")


def test_draft_roundtrip():
    d = make_draft()
    assert DraftPending.from_wire(d.to_wire()) == d
