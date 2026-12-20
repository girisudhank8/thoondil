"""Prefixed, time-sortable identifiers such as ``drf_01JFX3K8Q2...``."""

import re

from ulid import ULID

_PREFIX_RE = re.compile(r"^[a-z]{2,8}$")


def new_id(prefix: str) -> str:
    if not _PREFIX_RE.fullmatch(prefix):
        raise ValueError(f"id prefix must match {_PREFIX_RE.pattern}: {prefix!r}")
    return f"{prefix}_{ULID()}"
