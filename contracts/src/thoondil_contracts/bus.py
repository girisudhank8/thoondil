"""Redis Streams envelope: every entry has exactly one field, ``payload``,
holding the model's JSON. Kept free of any Redis dependency."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypeVar

from pydantic import ValidationError

from thoondil_contracts._base import ContractError, WireModel

PAYLOAD_FIELD = "payload"

T = TypeVar("T", bound=WireModel)


def encode(model: WireModel) -> dict[str, str]:
    return {PAYLOAD_FIELD: model.to_wire()}


def decode(fields: Mapping[str | bytes, str | bytes], model: type[T]) -> T:
    raw = fields.get(PAYLOAD_FIELD)
    if raw is None:
        raw = fields.get(PAYLOAD_FIELD.encode())
    if raw is None:
        raise ContractError(f"stream entry has no {PAYLOAD_FIELD!r} field")
    try:
        return model.from_wire(raw)
    except ValidationError as exc:
        raise ContractError(f"invalid {model.__name__} payload: {exc}") from exc
