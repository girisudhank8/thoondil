import json

import pytest

from thoondil_contracts import topics
from thoondil_contracts._base import ContractError
from thoondil_contracts.bus import PAYLOAD_FIELD, decode, encode
from thoondil_contracts.drafts import DraftDecision, DraftPending
from thoondil_contracts.messages import NormalizedMessage


def test_encode_decode_roundtrip(nm_dict):
    m = NormalizedMessage.model_validate(nm_dict)
    fields = encode(m)
    assert list(fields) == [PAYLOAD_FIELD]
    assert decode(fields, NormalizedMessage) == m


def test_decode_accepts_bytes(nm_dict):
    m = NormalizedMessage.model_validate(nm_dict)
    raw = {b"payload": m.to_wire().encode("utf-8")}
    assert decode(raw, NormalizedMessage) == m


def test_decode_ignores_unknown_fields(nm_dict):
    nm_dict["future_field"] = 1
    m = decode({"payload": json.dumps(nm_dict)}, NormalizedMessage)
    assert m.message_id == "msg_01JFX3K8Q2"


def test_decode_rejects_other_schema_version(nm_dict):
    nm_dict["schema"] = "normalized_message/2"
    with pytest.raises(ContractError):
        decode({"payload": json.dumps(nm_dict)}, NormalizedMessage)


def test_decode_missing_payload_raises():
    with pytest.raises(ContractError):
        decode({"body": "{}"}, NormalizedMessage)


def test_decode_bad_json_raises():
    with pytest.raises(ContractError) as exc:
        decode({"payload": "not json"}, NormalizedMessage)
    assert exc.value.__cause__ is not None


def test_topic_model_covers_draft_topics():
    assert topics.TOPIC_MODEL[topics.DRAFT_PENDING] is DraftPending
    assert topics.TOPIC_MODEL[topics.DRAFT_DECISION] is DraftDecision
    assert topics.TOPIC_MODEL[topics.MSG_INBOUND] is NormalizedMessage
    assert topics.MSG_OUTBOUND_REQUEST == "msg.outbound.request"
