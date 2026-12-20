"""Indicators (Module 3 -> Modules 2 and 4 on ``indicators.extracted``)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from thoondil_contracts._base import Sha256Hex, WireModel

IndicatorClass = Literal["observed", "claim", "inference"]
ExtractionPass = Literal["detectors", "llm"]


class DerivedIndicator(WireModel):
    type: str
    value: str
    cls: IndicatorClass = Field(alias="class")


class Indicator(WireModel):
    indicator_id: str
    case_ref: str
    conversation_id: str
    source_message_id: str
    source_sha256: Sha256Hex
    type: str
    value: str
    value_norm: str
    cls: IndicatorClass = Field(alias="class")
    span: tuple[int, int] | None = None
    detector: str
    valid_format: bool
    confidence: float = Field(ge=0, le=1)
    derived: list[DerivedIndicator] = []
    pass_: ExtractionPass = Field(alias="pass")
    source_grade: str | None = None  # in Module 3's model, absent from its JSON example
    info_grade: int | None = None


class IndicatorsExtracted(WireModel):
    schema_: Literal["indicators_extracted/1"] = Field("indicators_extracted/1", alias="schema")
    message_id: str
    case_ref: str
    conversation_id: str
    pass_: ExtractionPass = Field(alias="pass")
    indicators: list[Indicator]
