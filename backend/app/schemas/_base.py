"""Base model shared by every wire message."""

from __future__ import annotations

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, StringConstraints


class ContractError(ValueError):
    """A stream payload could not be decoded into its contract model."""


Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
"""A SHA-256 digest as 64 lowercase hex characters."""


class WireModel(BaseModel):
    """Immutable model serialised by alias, tolerant of unknown extra fields."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore", frozen=True)

    def to_wire(self) -> str:
        return self.model_dump_json(by_alias=True)

    @classmethod
    def from_wire(cls, data: str | bytes) -> Self:
        return cls.model_validate_json(data)
