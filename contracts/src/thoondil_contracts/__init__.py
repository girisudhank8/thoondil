"""Shared message contracts for the Thoondil honeypot modules."""

from thoondil_contracts._base import ContractError, Sha256Hex, WireModel
from thoondil_contracts.hashing import (
    GENESIS_HASH,
    canonical_sha256,
    chain_link,
    sha256_file,
    sha256_hex,
)
from thoondil_contracts.ids import new_id

__all__ = [
    "GENESIS_HASH",
    "ContractError",
    "Sha256Hex",
    "WireModel",
    "canonical_sha256",
    "chain_link",
    "new_id",
    "sha256_file",
    "sha256_hex",
]
