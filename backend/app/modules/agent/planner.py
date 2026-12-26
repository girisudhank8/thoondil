"""Next-move planner. Code decides what the reply should do, from what is still
unknown, what was just said and what was already asked; the drafter only words it.

Risky requests come first, then a contradiction, then the next useful question.
A question is not repeated within ``cooldown_turns`` suspect messages, nor asked
more than ``max_asks`` times (see ``Behaviour``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from app.modules.agent.analysis import analyze
from app.modules.agent.attachments import VOICE
from app.modules.agent.lessons import Lesson
from app.modules.agent.prompts import Turn
from app.schemas import SLOTS, LedgerSlot
from app.schemas.insight import AlertKind, DraftInsight, PlanAction, ScamType, TurnAnalysis


@dataclass(frozen=True)
class Behaviour:
    """How eagerly the agent asks. Real chats always use ``CURRENT``; the others are for
    experiments on the simulator."""

    name: str
    cooldown_turns: int = 3
    max_asks: int = 2
    warm_up_turns: int = 0  # suspect messages answered without a question at the start


CURRENT = Behaviour("current")

# Which question fits each scam best, in order. The payment question is moved to
# the front once they ask for money, and to the back before that.
PLAYBOOKS: dict[ScamType, tuple[str, tuple[LedgerSlot, ...]]] = {
    "task_job": ("a task or job scam", ("alternate_contact", "platform_or_website", "payment_identifier",
                                        "operator_names", "claimed_location")),
    "investment": ("an investment scam", ("platform_or_website", "payment_identifier", "operator_names",
                                          "alternate_contact", "claimed_location")),
    "digital_arrest": ("a digital arrest scam", ("operator_names", "claimed_location", "payment_identifier",
                                                 "alternate_contact", "platform_or_website")),
    "loan_app": ("a loan app scam", ("platform_or_website", "alternate_contact", "payment_identifier",
                                     "operator_names", "claimed_location")),
    "kyc_utility": ("a KYC or bill scam", ("operator_names", "alternate_contact", "payment_identifier",
                                           "platform_or_website", "claimed_location")),
    "parcel_fee": ("a parcel fee scam", ("operator_names", "payment_identifier", "alternate_contact",
                                         "platform_or_website", "claimed_location")),
    "unknown": ("this kind of chat", SLOTS),
}
SLOT_NAMES: dict[LedgerSlot, str] = {
    "payment_identifier": "payment details", "alternate_contact": "another contact",
    "platform_or_website": "the website or app", "operator_names": "a name or company",
    "claimed_location": "their location",
}
DEFLECT: dict[AlertKind, str] = {
    "otp_request": "an OTP, PIN or password", "id_document": "an ID document or photo",
    "remote_access": "a remote-access app", "video_call": "a video call",
}


@dataclass(frozen=True)
class TurnPlan:
    action: PlanAction
    reason: str  # shown to the officer
    objective: LedgerSlot | None = None
    missing: list[LedgerSlot] = field(default_factory=list)  # objective first
    guidance: str | None = None  # added to the prompt when the move is not a question
    probe: str | None = None  # which contradiction this reply raises
    lessons: tuple[Lesson, ...] = ()  # how officers improved replies in this situation
    detail: str | None = None  # sentence carrying the marked detail, in the reply's language


def plan(analysis: TurnAnalysis, missing: Sequence[LedgerSlot], asked: Sequence[tuple[LedgerSlot, int]],
         probed: Sequence[str], turn: int, behaviour: Behaviour = CURRENT) -> TurnPlan:
    """``asked``: (slot, suspect-message count when it was sent), one per question sent."""
    kinds = [a.kind for a in analysis.alerts]
    if "person_at_risk" in kinds:
        return TurnPlan("hand_over", "They may be a child or in distress. Consider taking over instead of approving.",
                        guidance="They may be a child, or in danger or distress. This matters more than anything "
                                 "above. Reply only to that, kindly and calmly, in one or two short sentences: "
                                 "show that you care and ask if they are safe right now. Do not mention the job, "
                                 "offer or money, and ask for no other details.")
    risky = next((k for k in kinds if k in DEFLECT), None)
    if risky:
        what = DEFLECT[risky]
        return TurnPlan("deflect", f"They asked for {what}. The reply avoids it without ending the chat.",
                        guidance=f"They asked for {what}. Do not give it or agree to it. Make one ordinary "
                                 "excuse, as this person would, and keep the chat friendly.")
    if "identity_challenge" in kinds:
        return TurnPlan("stay_in_character", "They suspect a bot or the police. The reply stays calm and in character.",
                        guidance="Part of their last message is an odd question about you. Do not answer that question "
                                 "or repeat any word of it. React as if it made no sense to you, for example \"Enna "
                                 "solreenga? Puriyala\" or \"What do you mean?\", then ask one thing about their offer.")
    for c in reversed(analysis.contradictions):
        key = f"{c.topic}:{c.earlier.lower()}|{c.latest.lower()}"
        if key not in probed:
            return TurnPlan("probe_contradiction", f"They said {c.earlier} earlier and {c.latest} now.", probe=key,
                            guidance=f"Earlier they said {c.earlier}, now they say {c.latest}. Ask about it "
                                     "casually, as someone who is confused, not as an accusation.")
    if not missing:
        return TurnPlan("wrap_up", "Every detail on the list has been collected. Consider ending the engagement.",
                        guidance="Keep the reply short and friendly. Ask nothing new.")
    label, order = PLAYBOOKS[analysis.scam_type]
    money = analysis.stage == "payment"
    if turn <= behaviour.warm_up_turns and not money:
        return TurnPlan("engage", "This behaviour starts with small talk before any question.",
                        guidance="Keep them talking with a short, natural reaction. Ask no question yet.")
    payment_rank = -1 if money else len(order)
    ranked = sorted(missing, key=lambda s: payment_rank if s == "payment_identifier" else order.index(s))
    if "new_contact" in kinds:  # just given; the profiling module may not have recorded it yet
        ranked = [s for s in ranked if s != "alternate_contact"]
    ready = [s for s in ranked if sum(a == s for a, _ in asked) < behaviour.max_asks
             and all(turn - t >= behaviour.cooldown_turns for a, t in asked if a == s)]
    if not ready:
        return TurnPlan("engage", "The open questions were asked recently, so the reply only keeps them talking.",
                        guidance="Keep them talking with a short, natural reaction. Do not repeat an earlier question.")
    slot = ready[0]
    if slot == "payment_identifier" and money:
        reason = "They asked for money, so this is the moment to learn where it should go."
    else:
        reason = f"Still unknown: {SLOT_NAMES[slot]}. It is the next useful question in {label}."
    return TurnPlan("ask", reason, slot, ready)


def plan_turn(turns: Sequence[Turn], missing: Sequence[LedgerSlot], asked: Sequence[tuple[LedgerSlot, int]] = (),
              probed: Sequence[str] = (), *, behaviour: Behaviour = CURRENT) -> tuple[DraftInsight, TurnPlan]:
    analysis = analyze(turns)
    p = plan(analysis, missing, asked, probed, sum(t["role"] == "suspect" for t in turns), behaviour)
    if turns and turns[-1]["text"].endswith(VOICE) and p.action not in ("hand_over", "deflect", "stay_in_character"):
        p = TurnPlan("engage", "They sent a voice note that was not written down. The reply asks them to type it.",
                     guidance="They sent a voice note that you could not play. Say so with an ordinary reason, such as a "
                              "bad speaker or a noisy place, and ask them to type it. Do not guess what they said.")
    return DraftInsight(**dict(analysis), action=p.action, objective=p.objective, reason=p.reason), p
