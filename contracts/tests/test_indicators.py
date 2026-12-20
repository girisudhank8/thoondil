import json

import pytest
from pydantic import ValidationError

from thoondil_contracts.indicators import Indicator, IndicatorsExtracted



def test_indicator_doc_example_parses(load_json):
    ind = Indicator.model_validate(load_json("indicator_v1.json"))
    assert ind.cls == "observed" and ind.pass_ == "detectors"
    assert ind.span == (38, 55)
    assert ind.derived[0].cls == "inference"
    assert ind.source_grade is None


def test_indicator_wire_keys(load_json):
    wire = json.loads(Indicator.model_validate(load_json("indicator_v1.json")).to_wire())
    assert wire["class"] == "observed" and wire["pass"] == "detectors"
    assert wire["derived"][0]["class"] == "inference"
    assert "cls" not in wire and "pass_" not in wire


def test_confidence_bounds(load_json):
    d = load_json("indicator_v1.json") | {"confidence": 1.2}
    with pytest.raises(ValidationError):
        Indicator.model_validate(d)


def test_indicators_extracted_envelope(load_json):
    ind = load_json("indicator_v1.json")
    ev = IndicatorsExtracted.model_validate(
        {"message_id": "msg_01J9Z", "case_ref": "TNCCPS/2026/0142",
         "conversation_id": "conv_tg_8842", "pass": "detectors", "indicators": [ind]}
    )
    assert json.loads(ev.to_wire())["schema"] == "indicators_extracted/1"
