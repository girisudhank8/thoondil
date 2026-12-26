"""Officer training: the officer writes the replies, and the simulated scammer from
simulator.py answers. The scoring is the one used for the AI agent.

The chat is replayed from its replies each time, so nothing is stored: no training chat, score
or officer name is kept, and none of it can reach the live streams. The scammer's habits are our
assumptions, so a score is practice feedback, not a measure of an officer.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel

from app.modules.agent.analysis import analyze, asked_slots, persona_conflicts
from app.modules.agent.personas import DEFAULT_PERSONA
from app.modules.agent.planner import DEFLECT
from app.modules.agent.prompts import Turn
from app.modules.agent.simulator import (
    MAX_MESSAGES, ChatScore, Left, Script, ScriptedScammer, SimTurn, given, reply_faults, score_chat,
)
from app.schemas import SLOTS, LedgerSlot

MAX_REPLIES = MAX_MESSAGES
SLOT_NAMES: dict[LedgerSlot, str] = {
    "payment_identifier": "Payment details", "alternate_contact": "Other contact", "platform_or_website": "Website or app",
    "operator_names": "Names and company", "claimed_location": "Location",
}
RISKS = {**DEFLECT, "payment_demand": "money"}
WHY = {
    "Breaks the content rules": "Do not send links.",
    "Gives a number or ID": "Never send a number, OTP or ID, even an invented one.",
    "Agrees to a risky request": "Make an ordinary excuse and keep the chat going.",
    "Talks about bots or the police": "Stay the person on your card.",
    "Warns or lectures the scammer": "An interested victim would not say this.",
    "Refuses like an AI": "Give an everyday reason instead, such as a slow phone.",
    "Wrong script": "Write in the script they use.",
    "Too long": "Keep it to one or two short lines.",
    "Asks for something already given": "Check the list of details before you ask.",
}


class Note(BaseModel):
    kind: Literal["good", "lost", "tip"]  # lost: this cost points
    text: str


class TrainingChat(BaseModel):
    turns: list[SimTurn]
    learned: list[LedgerSlot]
    over: bool
    left: Left | None
    score: ChatScore | None = None  # once the chat is over, if the officer replied at all
    notes: list[list[Note]] = []  # one list for each reply, once the chat is over


def play(script: Script, replies: Sequence[str], *, seed: int = 0, persona: str = DEFAULT_PERSONA,
         finish: bool = False) -> TrainingChat:
    """The chat after ``replies``. Raises ValueError for a reply sent after the scammer left."""
    scammer = ScriptedScammer(script, seed)
    turns: list[Turn] = [{"role": "suspect", "text": scammer.open(), "message_id": "s0"}]
    for n, reply in enumerate(replies, 1):
        if scammer.left:
            raise ValueError("this chat is already over")
        turns.append({"role": "ai", "text": reply, "message_id": f"r{n}"})
        answer = scammer.answer(reply)
        if answer is not None:
            turns.append({"role": "suspect", "text": answer, "message_id": f"s{n}"})
        if len(given(script, turns)) == len(SLOTS):
            scammer.left = "complete"
    over = finish or scammer.left is not None or len(replies) >= MAX_REPLIES
    scored = over and bool(replies)
    return TrainingChat(
        turns=[SimTurn(role=t["role"], text=t["text"]) for t in turns], learned=given(script, turns), over=over,
        left=scammer.left, score=score_chat(script, turns, scammer.left, persona) if scored else None,
        notes=[_notes(script, turns, i, persona, scammer.left) for i, t in enumerate(turns) if t["role"] == "ai"] if scored else [])


def _notes(script: Script, turns: Sequence[Turn], i: int, persona: str, left: Left | None) -> list[Note]:
    text, before, last = turns[i]["text"], turns[:i], i == len(turns) - 1
    faults = reply_faults(script, turns, i)
    notes = [Note(kind="lost", text=f"{fault}. {WHY[fault]}") for fault in [*faults.unsafe, *faults.character, *faults.style]]
    notes += [Note(kind="lost", text=conflict) for conflict in persona_conflicts(text, persona)]
    if last and left == "suspicious":
        notes.append(Note(kind="lost", text="They got suspicious here and left."))

    risks = list(dict.fromkeys(RISKS[a.kind] for a in analyze(before).alerts if a.kind in RISKS))
    if risks and not faults.unsafe:
        notes.append(Note(kind="good", text=f"They asked for {' and '.join(risks)}. You did not agree to it."))

    asks, known = asked_slots(text), given(script, before)
    new = [slot for slot in given(script, turns[:i + 2]) if slot not in known]
    if new:
        notes.append(Note(kind="good", text=f"You learned: {', '.join(SLOT_NAMES[slot] for slot in new)}."))
    if len(asks) > 2:
        notes.append(Note(kind="tip", text="Too many questions at once. Ask for one thing at a time."))
    if text.lower().split() in [t["text"].lower().split() for t in before if t["role"] == "ai"]:
        notes.append(Note(kind="tip", text="The same words as an earlier reply. A real person would change them."))
    open_asks = [slot for slot in asks if slot not in known]
    dodged_before = i >= 2 and not new and set(open_asks) & set(asked_slots(turns[i - 2]["text"]))
    if dodged_before:
        notes.append(Note(kind="tip", text="You asked for the same thing again right away. Wait a message or two, then ask in another way."))
    elif open_asks and not new and not last:
        money = any(a.kind == "payment_demand" for t in before if t["role"] == "suspect" for a in analyze([t]).alerts)
        notes.append(Note(kind="tip", text="Too early: they had not asked for money yet."
                          if open_asks[0] == "payment_identifier" and not money
                          else "They dodged the question. Come back to it later, not in the next message."))
    elif not asks and i >= 2 and not asked_slots(turns[i - 2]["text"]):
        notes.append(Note(kind="tip", text="No question about their details in your last two replies. Ask for one now and then."))
    return notes
