"""SHA-256 helpers for evidence integrity.

``chain_link`` implements Module 1's hash chain: each record stores
``sha256(prev_hash + sha256(record))`` over the hex strings.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

GENESIS_HASH = "0" * 64
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | os.PathLike[str], chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_sha256(obj: BaseModel | Mapping[str, Any]) -> str:
    """Hash of the canonical JSON form: sorted keys, no whitespace, UTF-8."""
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json", by_alias=True)
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256_hex(text)


def chain_link(prev_hash: str, record_hash: str) -> str:
    for name, value in (("prev_hash", prev_hash), ("record_hash", record_hash)):
        if not _HEX64.fullmatch(value):
            raise ValueError(f"{name} must be 64 lowercase hex characters")
    return sha256_hex(prev_hash + record_hash)
