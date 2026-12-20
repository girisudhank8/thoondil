"""Redis-backed stores the agent keeps beside its LangGraph state.

* ``ledger:{conversation_id}`` (hash): indicator_id -> LedgerEntry JSON. What the
  suspect has revealed so far, by objectives-ledger slot.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import redis
from pydantic import BaseModel

from thoondil_contracts import SLOTS, IndicatorClass, IndicatorsExtracted, LedgerSlot, slot_for


class LedgerEntry(BaseModel):
    indicator_id: str
    slot: LedgerSlot
    type: str
    value: str
    value_norm: str
    cls: IndicatorClass
    source_message_id: str
    detector: str


class LedgerStore(Protocol):
    def add(self, ev: IndicatorsExtracted) -> int: ...
    def entries(self, conversation_id: str) -> list[LedgerEntry]: ...
    def missing(self, conversation_id: str) -> list[LedgerSlot]: ...


def _key(conversation_id: str) -> str:
    return f"ledger:{conversation_id}"


class RedisLedgerStore:
    def __init__(self, r: redis.Redis) -> None:
        self._r = r

    def add(self, ev: IndicatorsExtracted) -> int:
        """Store the event's slot-mapped indicators; returns how many were new."""
        added = 0
        for ind in ev.indicators:
            slot = slot_for(ind.type)
            if slot is None:
                continue
            entry = LedgerEntry(
                indicator_id=ind.indicator_id, slot=slot, type=ind.type, value=ind.value,
                value_norm=ind.value_norm, cls=ind.cls, source_message_id=ind.source_message_id,
                detector=ind.detector,
            )
            added += self._r.hsetnx(_key(ind.conversation_id), ind.indicator_id,
                                    entry.model_dump_json())
        return added

    def entries(self, conversation_id: str) -> list[LedgerEntry]:
        raw: Sequence = self._r.hvals(_key(conversation_id))
        entries = [LedgerEntry.model_validate_json(v) for v in raw]
        return sorted(entries, key=lambda e: (SLOTS.index(e.slot), e.value))

    def missing(self, conversation_id: str) -> list[LedgerSlot]:
        filled = {e.slot for e in self.entries(conversation_id)}
        return [s for s in SLOTS if s not in filled]
