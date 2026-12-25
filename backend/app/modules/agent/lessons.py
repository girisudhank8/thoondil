"""Officer-taught lessons: an officer's edit, or a rejection with a reason, becomes an
example the agent follows the next time the same situation comes up.

A lesson starts as ``proposed`` and changes nothing until it has been tested on the
simulator and an officer switches it on. Lessons cross from one case to another, so
anything that could identify a case is kept out: numbers, IDs, links and marked details.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.modules.agent.analysis import AGREES_RE, DISCLOSURE_RE, asked_slots, persona_conflicts
from app.modules.agent.decoys import DETAILS
from app.modules.agent.languages import Language
from app.schemas import LINK_RE, DraftDecision, DraftPending, LedgerSlot
from app.schemas.insight import DraftInsight, PlanAction, ScamType

MAX_LESSONS = 2  # per reply
_IDENTIFIER_RE = re.compile(r"\d{4,}|@")
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+")

LessonStatus = Literal["proposed", "active", "off"]


class Situation(BaseModel):
    action: PlanAction
    objective: LedgerSlot | None = None
    scam_type: ScamType = "unknown"
    language: Language | None = None

    @classmethod
    def of(cls, insight: DraftInsight, language: Language | None) -> Situation:
        return cls(action=insight.action, objective=insight.objective, scam_type=insight.scam_type, language=language)


class LessonTest(BaseModel):
    """How simulated scammers reacted to the officer's wording and to the agent's usual one."""

    used: int  # replies that followed it
    unsafe: list[str]
    chats: int
    points_with: float
    points_without: float  # with the usual wording
    learned: int | None = None  # chats where the scammer gave the detail this lesson asks for
    learned_usual: int | None = None
    verdict: str = "no clear difference"
    at: datetime


class Lesson(BaseModel):
    lesson_id: str
    situation: Situation
    draft: str | None  # what the AI wrote
    better: str | None  # what the officer wrote instead
    note: str | None  # why the officer changed or rejected it
    officer_id: str
    simulated: bool
    created_at: datetime
    status: LessonStatus = "proposed"
    status_by: str | None = None
    status_at: datetime | None = None
    test: LessonTest | None = None

    def summary(self) -> str:
        return f"{self.officer_id}: {self.better or self.note}"


def shareable(text: str) -> str | None:
    """``text`` without its marked detail, or None if it still names something from the case."""
    kept = " ".join(s for s in _SENTENCE_END.split(text.strip()) if not any(d.find(s) for d in DETAILS))
    if not kept or _IDENTIFIER_RE.search(kept) or LINK_RE.search(kept) or any(d.find(kept) for d in DETAILS):
        return None
    return kept


def from_decision(pending: DraftPending, decision: DraftDecision, language: Language | None, *,
                  simulated: bool, at: datetime) -> Lesson | None:
    """The lesson in an officer's decision, or None when there is nothing safe to learn."""
    if pending.insight is None or pending.insight.action == "hand_over" or decision.action == "approve":
        return None
    draft, better = shareable(pending.text), None
    if decision.action == "edit":
        better = shareable(decision.edited_text)
        if better is None or better == draft or DISCLOSURE_RE.search(better) or AGREES_RE.search(better):
            return None
    note = shareable(decision.reason) if decision.reason else None
    if better is None and note is None:
        return None
    situation = Situation.of(pending.insight, language)
    asks = asked_slots(better or "")
    if situation.action == "ask" and len(asks) == 1:  # the officer may have asked for something else
        situation = situation.model_copy(update={"objective": asks[0]})
    return Lesson(lesson_id="les_" + pending.draft_id.removeprefix("drf_"),
                  situation=situation, draft=draft, better=better, note=note,
                  officer_id=decision.officer_id, simulated=simulated, created_at=at)


def pick(lessons: Iterable[Lesson], situation: Situation, persona: str | None) -> list[Lesson]:
    """The best lessons for a situation: same move, question and language; same scam first, then newest."""
    if situation.action == "hand_over":
        return []
    key = (situation.action, situation.objective, situation.language)
    fits = [x for x in lessons if (x.situation.action, x.situation.objective, x.situation.language) == key
            and not persona_conflicts(x.better or "", persona)]
    fits.sort(key=lambda x: (x.situation.scam_type == situation.scam_type, x.created_at), reverse=True)
    return fits[:MAX_LESSONS]


class FixedLessons:
    """A set list of lessons, whatever their status. The simulator tries lessons out with it."""

    def __init__(self, lessons: Sequence[Lesson]) -> None:
        self._lessons = list(lessons)

    def matching(self, situation: Situation, persona: str | None) -> list[Lesson]:
        return pick(self._lessons, situation, persona)

    def record(self, lesson: Lesson) -> None:
        return None
