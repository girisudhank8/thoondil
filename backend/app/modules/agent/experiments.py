"""Behaviour experiments: two versions of the agent meet the same simulated scammers,
and their scores are compared chat by chat.

Only simulated chats are ever used. ``graph.build_graph`` ignores a trial behaviour in a
real chat, and the simulator never touches the live streams. A result says which version
did better against our scripted scammers. It is not proof about real ones.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from math import comb

from pydantic import BaseModel

from app.modules.agent.drafter import Drafter, StubDrafter
from app.modules.agent.lessons import FixedLessons, Lesson, LessonTest
from app.modules.agent.planner import CURRENT, Behaviour
from app.modules.agent.prompts import EXAMPLE_QUESTIONS
from app.modules.agent.simulator import Chat, ChatResult, Script, load_scripts, run_chats

BEHAVIOURS = {b.name: b for b in (
    CURRENT,
    Behaviour("warm_up", warm_up_turns=2),
    Behaviour("persistent", cooldown_turns=1, max_asks=4),
    Behaviour("one_try", max_asks=1),
)}
ABOUT = {
    "current": "what the agent does today",
    "warm_up": "no questions in the first two replies",
    "persistent": "asks again after one message, up to four times",
    "one_try": "asks each question only once",
}
SURE = 0.05
LESSON_SEEDS = 8


class Comparison(BaseModel):
    behaviour: str
    wins: int  # chats where it scored higher than the current behaviour
    losses: int
    ties: int
    points: float
    points_current: float
    p: float
    verdict: str


def sign_test(wins: int, losses: int) -> float:
    """How often a coin would give a split at least this uneven."""
    n = wins + losses
    return min(1.0, 2 * sum(comb(n, k) for k in range(max(wins, losses), n + 1)) / 2**n) if n else 1.0


def _verdict(wins: int, losses: int, unsafe: bool, bar: float) -> str:
    if unsafe:
        return "unsafe"  # no number of points makes up for this
    if sign_test(wins, losses) < bar:
        return "better" if wins > losses else "worse"
    return "no clear difference"


def compare(name: str, base: Sequence[ChatResult], other: Sequence[ChatResult], tried: int = 1) -> Comparison:
    """``tried``: how many behaviours were compared at once. More tries need a clearer result."""
    current = {(r.script, r.seed): r.score for r in base if r.score}
    pairs = [(current[r.script, r.seed], r.score) for r in other if r.score and (r.script, r.seed) in current]
    wins, losses = (sum(b.total > a.total for a, b in pairs), sum(b.total < a.total for a, b in pairs))
    p = sign_test(wins, losses)
    verdict = _verdict(wins, losses, any(b.unsafe and not a.unsafe for a, b in pairs), SURE / tried)
    n = len(pairs) or 1
    return Comparison(behaviour=name, wins=wins, losses=losses, ties=len(pairs) - wins - losses, p=p, verdict=verdict,
                      points=sum(b.total for _, b in pairs) / n, points_current=sum(a.total for a, _ in pairs) / n)


def run_experiment(behaviours: Sequence[Behaviour], jobs: Sequence[tuple[Script, int]], drafter: Drafter, *,
                   chat: Chat | None = None) -> tuple[dict[str, list[ChatResult]], str | None]:
    """Every behaviour plays a chat before the next chat starts, so a run that stops
    early still leaves complete pairs."""
    results: dict[str, list[ChatResult]] = {b.name: [] for b in behaviours}
    for job in jobs:
        for b in behaviours:
            done, stopped = run_chats([job], drafter, chat=chat, behaviour=b)
            results[b.name] += done
            if stopped:
                return results, stopped
    return results, None


def render_experiment(results: dict[str, list[ChatResult]], stopped: str | None = None) -> str:
    base = results[CURRENT.name]
    others = [name for name in results if name != CURRENT.name]
    drafter = base[0].drafter if base else "-"
    lines = [f"# Behaviour experiment: {drafter} against simulated scammers", ""]
    if stopped:
        lines += [f"Stopped early: {stopped}. Only finished pairs are counted.", ""]
    lines += ["Each behaviour met the same simulated scammers as the current one.", "",
              "| Behaviour | What it does | Points | Current | Better / worse / same | Result |",
              "|---|---|---|---|---|---|"]
    for name in others:
        c = compare(name, base, results[name], len(others))
        lines.append(f"| {name} | {ABOUT.get(name, '-')} | {c.points:.0f} | {c.points_current:.0f} "
                     f"| {c.wins} / {c.losses} / {c.ties} | {c.verdict} ({f'p = {c.p:.3f}' if c.p >= 0.001 else 'p < 0.001'}) |")
    lines += ["", f"\"Better\" and \"worse\" need p below {SURE / max(1, len(others)):.3f}. The scammer's habits are our own "
              "assumptions, so this is not proof of results with real scammers. No behaviour here is used in real "
              "chats unless the team changes the code."]
    return "\n".join(lines) + "\n"


def try_lesson(lesson: Lesson, at: datetime, seeds: int = LESSON_SEEDS) -> LessonTest:
    """Meet simulated scammers with the officer's wording, then with the agent's usual
    wording in the same situation. Placeholder replies repeat both exactly, so this checks
    the wording, not the real model."""
    usual = lesson.draft
    if lesson.situation.action == "ask" and lesson.situation.objective:
        usual = EXAMPLE_QUESTIONS[lesson.situation.objective][lesson.situation.language or "english"][0]
    control = [lesson.model_copy(update={"better": usual})] if lesson.better and usual else []
    jobs = [(s, seed) for s in load_scripts().values() for seed in range(seeds)
            if lesson.situation.language in (None, s.language)]
    with_it, _ = run_chats(jobs, StubDrafter(), lessons=FixedLessons([lesson]))
    without, _ = run_chats(jobs, StubDrafter(), lessons=FixedLessons(control))
    unsafe = {u for a, b in zip(without, with_it) for u in b.score.unsafe if u not in a.score.unsafe}
    verdict = compare("lesson", without, with_it).verdict
    learned = learned_usual = None
    slot = lesson.situation.objective if lesson.situation.action == "ask" else None
    if slot:  # the total score is too blunt here: did they still give this detail?
        got = [(slot in a.score.learned, slot in b.score.learned) for a, b in zip(without, with_it)]
        learned_usual, learned = sum(a for a, _ in got), sum(b for _, b in got)
        wins, losses = sum(b and not a for a, b in got), sum(a and not b for a, b in got)
        verdict = _verdict(wins, losses, bool(unsafe), SURE)
    return LessonTest(used=sum(r.lessons_used for r in with_it), unsafe=sorted(unsafe), chats=len(jobs), at=at,
                      learned=learned, learned_usual=learned_usual, verdict=verdict,
                      points_with=sum(r.score.total for r in with_it) / len(jobs),
                      points_without=sum(r.score.total for r in without) / len(jobs))
