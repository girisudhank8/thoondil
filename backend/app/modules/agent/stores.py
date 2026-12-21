"""Redis-backed stores the agent keeps beside its LangGraph state.

* ``ledger:{conversation_id}`` (hash): indicator_id -> LedgerEntry JSON. What the
  suspect has revealed so far, by objectives-ledger slot.
* ``capability:latest`` (hash): conversation_id -> newest PlatformCapability JSON
  from Module 1.
* ``manual:{conversation_id}`` (hash): request_id -> what an officer typed while
  the engagement was taken over, so the AI knows it when it resumes.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import json

import redis
from pydantic import BaseModel

from app.modules.agent.personas import DEFAULT_PERSONA, PERSONAS
from app.modules.agent.prompts import Turn
from app.schemas import (
    SLOTS,
    IndicatorClass,
    IndicatorsExtracted,
    LedgerSlot,
    OutboundRequest,
    PlatformCapability,
    slot_for,
)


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


class CapabilityStore(Protocol):
    def put(self, cap: PlatformCapability) -> bool: ...
    def get(self, conversation_id: str) -> PlatformCapability | None: ...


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


CAPABILITY_KEY = "capability:latest"


class RedisCapabilityStore:
    """Newest capability per conversation. Read-compare-write is not atomic; the
    agent is the only writer (one consumer per group), so that is enough."""

    def __init__(self, r: redis.Redis) -> None:
        self._r = r

    def put(self, cap: PlatformCapability) -> bool:
        current = self.get(cap.conversation_id)
        if current is not None and cap.observed_at < current.observed_at:
            return False
        self._r.hset(CAPABILITY_KEY, cap.conversation_id, cap.to_wire())
        return True

    def get(self, conversation_id: str) -> PlatformCapability | None:
        raw = self._r.hget(CAPABILITY_KEY, conversation_id)
        return None if raw is None else PlatformCapability.from_wire(raw)


class ManualTurnStore(Protocol):
    def add(self, req: OutboundRequest) -> bool: ...
    def turns(self, conversation_id: str) -> list[Turn]: ...


class RedisManualTurnStore:
    def __init__(self, r: redis.Redis) -> None:
        self._r = r

    def add(self, req: OutboundRequest) -> bool:
        """Remember an officer-typed reply; False when it is already known."""
        value = json.dumps({"text": req.text, "message_id": req.request_id,
                            "at": req.not_before.isoformat()})
        return bool(self._r.hsetnx(f"manual:{req.conversation_id}", req.request_id, value))

    def turns(self, conversation_id: str) -> list[Turn]:
        rows = [json.loads(v) for v in self._r.hvals(f"manual:{conversation_id}")]
        rows.sort(key=lambda row: (row["at"], row["message_id"]))
        return [{"role": "investigator", "text": row["text"], "message_id": row["message_id"]}
                for row in rows]


class PersonaStore(Protocol):
    def get(self, engagement_id: str) -> str: ...
    def set(self, engagement_id: str, persona_id: str) -> None: ...


PERSONA_KEY = "persona:engagement"


class RedisPersonaStore:
    """Persona per engagement, hash ``persona:engagement``. Module 2 owns it; the
    engagements table stays Module 4's."""

    def __init__(self, r: redis.Redis) -> None:
        self._r = r

    def get(self, engagement_id: str) -> str:
        return self._r.hget(PERSONA_KEY, engagement_id) or DEFAULT_PERSONA

    def set(self, engagement_id: str, persona_id: str) -> None:
        if persona_id not in PERSONAS:
            raise ValueError(f"unknown persona {persona_id!r}")
        self._r.hset(PERSONA_KEY, engagement_id, persona_id)


class ConversationIndex(Protocol):
    def add(self, engagement_id: str, conversation_id: str) -> None: ...
    def conversations(self, engagement_id: str) -> list[str]: ...


class RedisConversationIndex:
    """Conversations seen per engagement (set ``engagement:{id}:conversations``), so a
    ``case.control`` command reaches every conversation of its engagement."""

    def __init__(self, r: redis.Redis) -> None:
        self._r = r

    def add(self, engagement_id: str, conversation_id: str) -> None:
        self._r.sadd(f"engagement:{engagement_id}:conversations", conversation_id)

    def conversations(self, engagement_id: str) -> list[str]:
        return sorted(self._r.smembers(f"engagement:{engagement_id}:conversations"))
