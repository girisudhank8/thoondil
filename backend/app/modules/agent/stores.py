"""Redis-backed stores the agent keeps beside its LangGraph state.

* ``ledger:{conversation_id}`` (hash): indicator_id -> LedgerEntry JSON. What the
  suspect has revealed so far, by objectives-ledger slot.
* ``capability:latest`` (hash): conversation_id -> newest PlatformCapability JSON
  from Module 1.
* ``manual:{conversation_id}`` (hash): request_id -> what an officer typed while
  the engagement was taken over, so the AI knows it when it resumes.
* ``decoy:detail`` (hash): marked detail -> Decoy JSON, and ``decoy:conversation``
  (hash): conversation_id -> its marked detail.
* ``lessons`` (hash): lesson_id -> Lesson JSON.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

import json

import redis
from pydantic import BaseModel

from app.modules.agent.decoys import DETAIL_BY_ID, DETAILS, MarkedDetail
from app.modules.agent.lessons import Lesson, LessonStatus, LessonTest, Situation, pick
from app.modules.agent.personas import DEFAULT_PERSONA, PERSONAS
from app.modules.agent.prompts import Turn
from app.schemas import (
    SLOTS,
    IndicatorClass,
    IndicatorsExtracted,
    LedgerSlot,
    OutboundRequest,
    PlatformCapability,
    sha256_hex,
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


class Decoy(BaseModel):
    detail_id: str
    conversation_id: str
    case_ref: str
    simulated: bool
    planted_message_id: str | None = None  # the first reply that carried it
    planted_at: datetime | None = None

    @property
    def detail(self) -> MarkedDetail:
        return DETAIL_BY_ID[self.detail_id]


class DecoyStore(Protocol):
    def get(self, conversation_id: str) -> Decoy | None: ...
    def assign(self, conversation_id: str, case_ref: str, *, simulated: bool, avoid: str = "") -> Decoy | None: ...
    def mark_planted(self, conversation_id: str, message_id: str, at: datetime) -> None: ...
    def repeated_in(self, text: str, conversation_id: str, *, simulated: bool) -> list[Decoy]: ...


DECOY_DETAIL_KEY = "decoy:detail"
DECOY_CONVERSATION_KEY = "decoy:conversation"


class RedisDecoyStore:
    """Which conversation owns which marked detail. A detail belongs to one
    conversation for good: once every detail is taken, new chats get none."""

    def __init__(self, r: redis.Redis) -> None:
        self._r = r

    def _load(self, detail_id: str) -> Decoy | None:
        raw = self._r.hget(DECOY_DETAIL_KEY, detail_id)
        return None if raw is None else Decoy.model_validate_json(raw)

    def get(self, conversation_id: str) -> Decoy | None:
        detail_id = self._r.hget(DECOY_CONVERSATION_KEY, conversation_id)
        return None if detail_id is None else self._load(detail_id)

    def assign(self, conversation_id: str, case_ref: str, *, simulated: bool, avoid: str = "") -> Decoy | None:
        """This conversation's detail, claiming a free one that ``avoid`` does not touch."""
        existing = self.get(conversation_id)
        if existing is not None:
            return existing
        start = int(sha256_hex(conversation_id), 16) % len(DETAILS)
        for detail in (*DETAILS[start:], *DETAILS[:start]):
            if detail.touches(avoid):
                continue
            decoy = Decoy(detail_id=detail.id, conversation_id=conversation_id, case_ref=case_ref,
                          simulated=simulated)
            if not self._r.hsetnx(DECOY_DETAIL_KEY, detail.id, decoy.model_dump_json()):
                owner = self._load(detail.id)
                if owner is None or owner.conversation_id != conversation_id:
                    continue  # taken; our own claim from a run that failed half-way is reused
                decoy = owner
            self._r.hset(DECOY_CONVERSATION_KEY, conversation_id, detail.id)
            return decoy
        return None

    def mark_planted(self, conversation_id: str, message_id: str, at: datetime) -> None:
        decoy = self.get(conversation_id)
        if decoy is None or decoy.planted_message_id is not None:
            return
        planted = decoy.model_copy(update={"planted_message_id": message_id, "planted_at": at})
        self._r.hset(DECOY_DETAIL_KEY, decoy.detail_id, planted.model_dump_json())

    def repeated_in(self, text: str, conversation_id: str, *, simulated: bool) -> list[Decoy]:
        """Details sent in another conversation that ``text`` repeats. Simulated chats
        are only compared with simulated ones."""
        decoys = [Decoy.model_validate_json(raw) for raw in self._r.hvals(DECOY_DETAIL_KEY)]
        return [d for d in decoys if d.planted_message_id is not None and d.conversation_id != conversation_id
                and d.simulated == simulated and d.detail.find(text)]


class LessonStore(Protocol):
    def record(self, lesson: Lesson) -> None: ...
    def matching(self, situation: Situation, persona: str | None) -> list[Lesson]: ...


LESSONS_KEY = "lessons"


class RedisLessonStore:
    def __init__(self, r: redis.Redis) -> None:
        self._r = r

    def record(self, lesson: Lesson) -> None:
        self._r.hsetnx(LESSONS_KEY, lesson.lesson_id, lesson.model_dump_json())  # a retried dispatch adds nothing

    def all(self) -> list[Lesson]:
        """Newest first."""
        lessons = [Lesson.model_validate_json(raw) for raw in self._r.hvals(LESSONS_KEY)]
        return sorted(lessons, key=lambda x: x.created_at, reverse=True)

    def get(self, lesson_id: str) -> Lesson | None:
        raw = self._r.hget(LESSONS_KEY, lesson_id)
        return None if raw is None else Lesson.model_validate_json(raw)

    def matching(self, situation: Situation, persona: str | None) -> list[Lesson]:
        return pick((x for x in self.all() if x.status == "active"), situation, persona)

    def save_test(self, lesson_id: str, test: LessonTest) -> Lesson:
        return self._update(lesson_id, test=test)

    def set_status(self, lesson_id: str, status: LessonStatus, officer_id: str, at: datetime) -> Lesson:
        """Switch a lesson on or off. ValueError unless it passed a simulator test first."""
        lesson = self.get(lesson_id)
        if lesson is None:
            raise KeyError(lesson_id)
        if status == "active" and lesson.test is None:
            raise ValueError("Test this lesson on the simulator first.")
        if status == "active" and lesson.test.unsafe:
            raise ValueError("This lesson led to an unsafe reply in its test, so it cannot be used.")
        return self._update(lesson_id, status=status, status_by=officer_id, status_at=at)

    def _update(self, lesson_id: str, **changes) -> Lesson:
        lesson = self.get(lesson_id)
        if lesson is None:
            raise KeyError(lesson_id)
        lesson = lesson.model_copy(update=changes)
        self._r.hset(LESSONS_KEY, lesson_id, lesson.model_dump_json())
        return lesson
