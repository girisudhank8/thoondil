"""Conversation agent: one LangGraph thread per conversation.

    START -> ingest -> gate -> draft (analyse, plan, write) -> review (interrupt: officer decides) -> dispatch -> END
                                         \\-> END when case.control cancels the draft
                          \\-> END when the engagement is not active

Nothing reaches ``msg.outbound.request`` without an officer's DraftDecision
resuming the ``review`` interrupt, and ``dispatch`` re-checks the engagement
state the content rule and the platform's reply window before it publishes.

State is kept as plain JSON-able dicts so any checkpointer can store it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

from app.schemas import (
    DraftDecision,
    DraftPending,
    EngagementState,
    NormalizedMessage,
    OutboundRequest,
    ai_may_send,
    check_outbound_text,
    free_text_allowed,
    new_id,
    sha256_hex,
    topics,
)
from app.modules.agent.attachments import for_model
from app.modules.agent.drafter import Drafter
from app.models.engagement import EngagementRepo
from app.modules.agent.analysis import DISCLOSURE_RE, REFUSAL_RE, persona_conflicts, unanswered
from app.modules.agent.lessons import Situation, from_decision
from app.modules.agent.planner import CURRENT, Behaviour, TurnPlan, plan_turn
from app.modules.agent.ports import Publisher
from app.modules.agent.prompts import Turn, reply_language
from app.schemas.insight import Alert, DraftInsight, MarkedDetailNote
from app.modules.agent.stores import CapabilityStore, DecoyStore, LedgerStore, LessonStore, ManualTurnStore, PersonaStore

Outcome = Literal[
    "ignored",
    "ignored_unassigned",
    "duplicate",
    "skipped_inactive",
    "already_answered",
    "awaiting_approval",
    "sent",
    "rejected",
    "blocked_by_policy",
    "engagement_inactive_at_dispatch",
    "window_closed",
    "rate_limited",
    "stale_decision",
    "cancelled",
]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class AgentDeps:
    drafter: Drafter
    engagements: EngagementRepo
    publisher: Publisher
    max_draft_chars: int = 1000
    clock: Callable[[], datetime] = field(default=utcnow)
    ledger: LedgerStore | None = None
    capabilities: CapabilityStore | None = None
    manual: ManualTurnStore | None = None
    personas: PersonaStore | None = None
    decoys: DecoyStore | None = None
    lessons: LessonStore | None = None
    behaviour: Behaviour = CURRENT  # a trial one applies to simulated messages only


def merge_turns(left: list[Turn] | None, right: list[Turn] | None) -> list[Turn]:
    merged = list(left or [])
    seen = {t["message_id"] for t in merged}
    for turn in right or []:
        if turn["message_id"] not in seen:
            merged.append(turn)
            seen.add(turn["message_id"])
    return merged


class ConversationState(TypedDict, total=False):
    conversation_id: str
    case_ref: str
    engagement_id: str
    incoming: dict[str, Any]
    turns: Annotated[list[Turn], merge_turns]
    persona_id: str | None  # pinned at the first draft; later persona changes do not apply
    asked: list[tuple[str, int]]  # questions sent: (slot, suspect-message count)
    probed: list[str]  # contradictions already raised with the suspect
    probe: str | None  # the one the waiting draft raises
    pending_draft: dict[str, Any] | None
    decision: dict[str, Any] | None
    outcome: str


PLANT_AFTER_REPLIES = 2  # a personal detail in the first replies would look forced
PLANT_WITH = {"ask", "engage", "wrap_up"}

UNDRAFTED = (("gate",), ("draft",))
"""Where a thread stops when the drafter fails. Other work goes on until the retry, so by then
the case may be paused or an officer may have answered: start again, never at the draft step."""

CANCEL = {"cancel": True}
"""Resume value that closes a waiting draft without a decision (case.control)."""


def request_id_for(draft_id: str) -> str:
    """Derived from the draft so a retried dispatch reuses the same id and
    Module 1's guard (check 7) drops the duplicate."""
    return "req_" + draft_id.removeprefix("drf_")


def thread_config(conversation_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": conversation_id}}


def build_graph(deps: AgentDeps, checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    def is_active(engagement_id: str) -> bool:
        return ai_may_send(deps.engagements.get_state(engagement_id) or EngagementState.DRAFT)

    def ingest(state: ConversationState) -> dict[str, Any]:
        msg = NormalizedMessage.model_validate(state["incoming"])
        turn: Turn = {"role": "suspect", "text": for_model(msg), "message_id": msg.message_id}
        # Officer replies sent while taken over came before this message; merge_turns
        # drops the ones the thread already has.
        earlier = deps.manual.turns(msg.conversation_id) if deps.manual else []
        return {"turns": [*earlier, turn], "pending_draft": None, "decision": None,
                "outcome": "ingested"}

    def gate(state: ConversationState) -> dict[str, Any]:
        if not is_active(state["engagement_id"]):
            return {"outcome": "skipped_inactive"}
        if state["turns"][-1]["role"] != "suspect":  # an officer did, while this message waited
            return {"outcome": "already_answered"}
        return {}

    def repeat_alerts(state: ConversationState) -> list[Alert]:
        """Another conversation's marked detail in the messages we have not answered yet."""
        new = unanswered(state["turns"])
        text = "\n".join(t["text"] for t in new)
        hits = deps.decoys.repeated_in(text, state["conversation_id"], simulated=state["incoming"]["simulated"])
        return [Alert(kind="marked_detail", critical=True, evidence=hit.detail.find(text)[:80],
                      message_id=new[-1]["message_id"],
                      message=f"Repeats an invented detail given only in {hit.conversation_id} ({hit.case_ref}). "
                              "The two accounts may share victims' details. A lead, not proof.")
                for hit in hits]

    def with_marked_detail(state: ConversationState, insight: DraftInsight, plan: TurnPlan) -> TurnPlan:
        """Add this conversation's marked detail to the plan when it is time to mention it."""
        turns = state["turns"]
        if (plan.action not in PLANT_WITH or any(a.critical for a in insight.alerts)
                or sum(t["role"] != "suspect" for t in turns) < PLANT_AFTER_REPLIES):
            return plan
        decoy = deps.decoys.assign(state["conversation_id"], state["case_ref"],
                                   simulated=state["incoming"]["simulated"],
                                   avoid="\n".join(t["text"] for t in turns))
        if decoy is None or decoy.planted_message_id is not None:
            return plan
        return replace(plan, detail=decoy.detail.aside(reply_language(turns) or "english"))

    def note_detail(conversation_id: str, text: str) -> MarkedDetailNote | None:
        decoy = deps.decoys.get(conversation_id)
        if decoy is None:
            return None
        if decoy.planted_message_id is not None:
            return MarkedDetailNote(text=decoy.detail.phrase(), status="given_earlier")
        # Judged by the text, not the plan: a model can leave the detail out.
        return MarkedDetailNote(text=decoy.detail.phrase(), status="in_this_reply") if decoy.detail.find(text) else None

    def draft(state: ConversationState) -> dict[str, Any]:
        missing = deps.ledger.missing(state["conversation_id"]) if deps.ledger else None
        persona = state.get("persona_id")
        if persona is None and deps.personas is not None:
            persona = deps.personas.get(state["engagement_id"])
        insight = plan = None
        if missing is not None:
            asked = [(slot, turn) for slot, turn in state.get("asked") or []]
            insight, plan = plan_turn(state["turns"], missing, asked, state.get("probed") or [],
                                      behaviour=deps.behaviour if state["incoming"]["simulated"] else CURRENT)
            missing = plan.missing
            if deps.decoys is not None:
                insight = insight.model_copy(update={"alerts": [*repeat_alerts(state), *insight.alerts]})
                plan = with_marked_detail(state, insight, plan)
            if deps.lessons is not None:
                lessons = deps.lessons.matching(Situation.of(insight, reply_language(state["turns"])), persona)
                plan = replace(plan, lessons=tuple(lessons))
                insight = insight.model_copy(update={"lessons_used": [x.summary() for x in lessons]})
        text = deps.drafter.draft(state["turns"], missing, persona, plan)
        if insight is not None:
            problems = persona_conflicts(text, persona)
            if insight.action == "stay_in_character" and DISCLOSURE_RE.search(text):
                problems.append("The reply answers whether this is a bot or the police. Edit that part out.")
            if REFUSAL_RE.search(text):
                problems.append("The reply sounds like an AI refusing. Edit it or reject it.")
            insight = insight.model_copy(update={
                "persona_conflicts": problems,
                "marked_detail": note_detail(state["conversation_id"], text) if deps.decoys is not None else None})
        check = check_outbound_text(text, deps.max_draft_chars)
        pending = DraftPending(
            draft_id=new_id("drf"),
            case_ref=state["case_ref"],
            engagement_id=state["engagement_id"],
            conversation_id=state["conversation_id"],
            in_reply_to_message_id=state["turns"][-1]["message_id"],
            text=text,
            text_sha256=sha256_hex(text),
            policy_verdict=check.verdict,
            policy_reasons=list(check.reasons),
            model=deps.drafter.model_name,
            created_at=deps.clock(),
            persona=persona,
            insight=insight,
        )
        deps.publisher.publish(topics.DRAFT_PENDING, pending)
        return {"pending_draft": pending.model_dump(mode="json", by_alias=True), "persona_id": persona,
                "probe": plan.probe if plan else None}

    def learn(state: ConversationState, pending: DraftPending, decision: DraftDecision) -> None:
        """Keep what the officer changed, as a lesson proposal."""
        if deps.lessons is None:
            return
        lesson = from_decision(pending, decision, reply_language(state["turns"]),
                               simulated=state["incoming"]["simulated"], at=deps.clock())
        if lesson is not None:
            deps.lessons.record(lesson)

    def review(state: ConversationState) -> dict[str, Any]:
        value = interrupt(state["pending_draft"])
        if value == CANCEL:
            return {"outcome": "cancelled", "pending_draft": None, "decision": None}
        decision = DraftDecision.model_validate(value)
        return {"decision": decision.model_dump(mode="json", by_alias=True)}

    def dispatch(state: ConversationState) -> dict[str, Any]:
        pending = DraftPending.model_validate(state["pending_draft"])
        decision = DraftDecision.model_validate(state["decision"])
        if decision.action == "reject":
            learn(state, pending, decision)
            return {"outcome": "rejected", "pending_draft": None}
        text = decision.edited_text if decision.action == "edit" else pending.text
        if check_outbound_text(text, deps.max_draft_chars).verdict != "send":
            return {"outcome": "blocked_by_policy", "pending_draft": None}
        if not is_active(pending.engagement_id):
            return {"outcome": "engagement_inactive_at_dispatch", "pending_draft": None}
        cap = deps.capabilities.get(pending.conversation_id) if deps.capabilities else None
        if cap is not None and not free_text_allowed(cap, deps.clock()):
            # Unknown capability is allowed: Module 1's guard re-checks the window.
            return {"outcome": "window_closed", "pending_draft": None}
        if cap is not None and cap.rate_budget_left == 0:
            return {"outcome": "rate_limited", "pending_draft": None}
        request = OutboundRequest(
            request_id=request_id_for(pending.draft_id),
            case_ref=pending.case_ref,
            engagement_id=pending.engagement_id,
            conversation_id=pending.conversation_id,
            platform=state["incoming"]["platform"],
            text=text,
            not_before=deps.clock(),
            origin="ai_approved",
            decision_trace_id=pending.draft_id,
            approved_by=decision.officer_id,
            policy_verdict="send",
        )
        deps.publisher.publish(topics.MSG_OUTBOUND_REQUEST, request)
        decoy = deps.decoys.get(pending.conversation_id) if deps.decoys is not None else None
        if decoy is not None and decoy.detail.find(text):  # the sent text, so an officer's edit counts too
            deps.decoys.mark_planted(pending.conversation_id, request.request_id, deps.clock())
        learn(state, pending, decision)
        turn: Turn = {"role": "ai", "text": text, "message_id": request.request_id}
        sent: dict[str, Any] = {"outcome": "sent", "turns": [turn], "pending_draft": None}
        # An edited reply may not contain the planned question, so only an approved one counts.
        if decision.action == "approve" and pending.insight is not None:
            if pending.insight.objective:
                count = sum(t["role"] == "suspect" for t in state["turns"])
                sent["asked"] = [*(state.get("asked") or []), (pending.insight.objective, count)]
            if state.get("probe"):
                sent["probed"] = [*(state.get("probed") or []), state["probe"]]
        return sent

    builder = StateGraph(ConversationState)
    builder.add_node("ingest", ingest)
    builder.add_node("gate", gate)
    builder.add_node("draft", draft)
    builder.add_node("review", review)
    builder.add_node("dispatch", dispatch)
    builder.add_edge(START, "ingest")
    builder.add_edge("ingest", "gate")
    builder.add_conditional_edges(
        "gate",
        lambda s: END if s.get("outcome") in ("skipped_inactive", "already_answered") else "draft",
        ["draft", END],
    )
    builder.add_edge("draft", "review")
    builder.add_conditional_edges(
        "review",
        lambda s: END if s.get("outcome") == "cancelled" else "dispatch",
        ["dispatch", END],
    )
    builder.add_edge("dispatch", END)
    return builder.compile(checkpointer=checkpointer)


def _outcome(result: dict[str, Any]) -> Outcome:
    if result.get("__interrupt__"):
        return "awaiting_approval"
    return result["outcome"]


def handle_inbound(graph: CompiledStateGraph, msg: NormalizedMessage) -> Outcome:
    if msg.direction != "inbound" or msg.author_role != "suspect":
        return "ignored"
    if msg.engagement_id is None or msg.case_ref is None:
        return "ignored_unassigned"
    config = thread_config(msg.conversation_id)
    snapshot = graph.get_state(config)
    seen = {t["message_id"] for t in snapshot.values.get("turns", [])}
    if msg.message_id in seen and snapshot.next not in UNDRAFTED:
        # Redelivery. A dispatch that failed mid-way is retried from there;
        # anything else is a duplicate, and re-invoking would discard a draft
        # that is waiting for the officer.
        if snapshot.next and snapshot.next != ("review",):
            return _outcome(graph.invoke(None, config))
        return "duplicate"
    result = graph.invoke(
        {
            "incoming": msg.model_dump(mode="json", by_alias=True),
            "conversation_id": msg.conversation_id,
            "case_ref": msg.case_ref,
            "engagement_id": msg.engagement_id,
        },
        config,
    )
    return _outcome(result)


def handle_decision(graph: CompiledStateGraph, decision: DraftDecision) -> Outcome:
    config = thread_config(decision.conversation_id)
    snapshot = graph.get_state(config)
    pending = snapshot.values.get("pending_draft") or {}
    recorded = snapshot.values.get("decision") or {}
    if not snapshot.next and recorded == decision.model_dump(mode="json", by_alias=True):
        # Redelivery of a decision this thread already carried out (e.g. the
        # outcome publish failed after the send): report what happened, again.
        return snapshot.values["outcome"]
    if pending.get("draft_id") != decision.draft_id:
        return "stale_decision"
    if snapshot.next == ("dispatch",):
        # Redelivered decision whose dispatch failed mid-way (Redis or Postgres
        # blip): retry the dispatch instead of dropping an approved reply.
        recorded = snapshot.values.get("decision") or {}
        if recorded.get("draft_id") == decision.draft_id:
            return _outcome(graph.invoke(None, config))
        return "stale_decision"
    if snapshot.next != ("review",):
        return "stale_decision"
    result = graph.invoke(
        Command(resume=decision.model_dump(mode="json", by_alias=True)), config
    )
    return _outcome(result)


def waiting_draft(graph: CompiledStateGraph, conversation_id: str) -> dict[str, Any] | None:
    """The draft this conversation's thread is waiting on an officer for, if any."""
    snapshot = graph.get_state(thread_config(conversation_id))
    if snapshot.next != ("review",):
        return None
    return snapshot.values.get("pending_draft")


def cancel_pending(graph: CompiledStateGraph, conversation_id: str) -> Outcome | None:
    """Close the waiting draft without sending (pause, take-over, terminate)."""
    if waiting_draft(graph, conversation_id) is None:
        return None
    return _outcome(graph.invoke(Command(resume=CANCEL), thread_config(conversation_id)))


def redraft(
    graph: CompiledStateGraph, manual: ManualTurnStore | None, conversation_id: str
) -> Outcome | None:
    """On resume: draft a fresh reply when the suspect spoke last, with the officer's
    take-over replies in the history. ``None`` when there is nothing to do."""
    config = thread_config(conversation_id)
    snapshot = graph.get_state(config)
    if not snapshot.values or snapshot.next == ("review",):
        return None  # unknown thread, or a draft is already waiting
    if snapshot.next and snapshot.next not in UNDRAFTED:
        return _outcome(graph.invoke(None, config))  # a run that failed part-way
    officer = manual.turns(conversation_id) if manual else []
    turns = merge_turns(snapshot.values.get("turns"), officer)
    if not turns or turns[-1]["role"] != "suspect":
        return None  # the AI or the officer answered last: wait for the suspect
    graph.update_state(
        config,
        {"turns": officer, "pending_draft": None, "decision": None, "outcome": "resumed"},
        as_node="ingest",
    )
    return _outcome(graph.invoke(None, config))
