import json

import pytest
from pydantic import ValidationError

from thoondil_contracts.messages import NormalizedMessage


def test_doc_example_parses(nm_dict):
    m = NormalizedMessage.model_validate(nm_dict)
    assert m.attachments[0].size == 84211
    assert "pannunga" in m.text
    assert m.sender.handle == "@demo_recruiter_01"
    assert m.received_at.utcoffset().total_seconds() == 5.5 * 3600


def test_wire_uses_doc_keys(nm_dict):
    wire = json.loads(NormalizedMessage.model_validate(nm_dict).to_wire())
    assert wire["schema"] == "normalized_message/1"
    assert wire["attachments"][0]["bytes"] == 84211
    assert "schema_" not in wire and "size" not in wire["attachments"][0]


def test_unassigned_message_allowed(nm_dict):
    nm_dict.update(engagement_id=None, case_ref=None)
    assert NormalizedMessage.model_validate(nm_dict).engagement_id is None


def test_bad_sha_rejected(nm_dict):
    nm_dict["raw_sha256"] = "..."
    with pytest.raises(ValidationError):
        NormalizedMessage.model_validate(nm_dict)


def test_naive_received_at_rejected(nm_dict):
    nm_dict["received_at"] = "2026-12-19T18:21:08"
    with pytest.raises(ValidationError):
        NormalizedMessage.model_validate(nm_dict)
