"""Routes the agent's input streams to the graph and the stores.

The runner hands every stream entry to ``ConversationService.handle``; the
returned string is only logged. A ``ContractError`` (bad payload) propagates so
the runner dead-letters the entry.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime

from langgraph.graph.state import CompiledStateGraph

from app.schemas import (
    CaseControl,
    ControlCommand,
    DraftDecision,
    DraftOutcome,
    IndicatorsExtracted,
    OutboundRequest,
    PlatformCapability,
    decode,
    topics,
)
from app.modules.agent.graph import (
    cancel_pending,
    handle_decision,
    handle_inbound,
    redraft,
    request_id_for,
    utcnow,
    waiting_draft,
)
from app.modules.agent.ports import Publisher
from app.modules.agent.stores import CapabilityStore, ConversationIndex, LedgerStore, ManualTurnStore


class ConversationService:
    def __init__(
        self,
        graph: CompiledStateGraph,
        publisher: Publisher,
        ledger: LedgerStore | None = None,
        capabilities: CapabilityStore | None = None,
        manual: ManualTurnStore | None = None,
        conversations: ConversationIndex | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.graph = graph
        self._publisher = publisher
        self._ledger = ledger
        self._capabilities = capabilities
        self._manual = manual
        self._conversations = conversations
        self._clock = clock
        # Store updates come first: the runner handles a batch stream by stream in
        # this order, so a draft in the same batch already sees them.
        streams = []
        if ledger is not None:
            streams.append(topics.INDICATORS_EXTRACTED)
        if capabilities is not None:
            streams.append(topics.PLATFORM_CAPABILITY)
        if manual is not None:
            streams.append(topics.MSG_OUTBOUND_REQUEST)
        # case.control after msg.inbound: a message and a take-over in one batch
        # produce a draft that the take-over then cancels, never one drafted after it.
        control = (topics.CASE_CONTROL,) if conversations is not None else ()
        self.streams: tuple[str, ...] = (*streams, topics.MSG_INBOUND, *control, topics.DRAFT_DECISION)

    def handle(self, stream: str, fields: Mapping) -> str:
        model = decode(fields, topics.TOPIC_MODEL[stream])
        if stream == topics.MSG_INBOUND:
            if self._conversations is not None and model.engagement_id:
                self._conversations.add(model.engagement_id, model.conversation_id)
            return handle_inbound(self.graph, model)
        if stream == topics.CASE_CONTROL and self._conversations is not None:
            return self._control(model)
        if stream == topics.DRAFT_DECISION:
            return self._decide(model)
        if stream == topics.INDICATORS_EXTRACTED and self._ledger is not None:
            return self._indicators(model)
        if stream == topics.PLATFORM_CAPABILITY and self._capabilities is not None:
            return self._capability(model)
        if stream == topics.MSG_OUTBOUND_REQUEST and self._manual is not None:
            return self._outbound(model)
        raise ValueError(f"no handler for stream {stream!r}")

    def _indicators(self, ev: IndicatorsExtracted) -> str:
        return f"ledger+{self._ledger.add(ev)}"

    def _capability(self, cap: PlatformCapability) -> str:
        return "capability" if self._capabilities.put(cap) else "capability_stale"

    def _outbound(self, req: OutboundRequest) -> str:
        if req.origin != "human_manual":
            return "ignored_own"  # the agent's own approved replies are already in the thread
        return "manual_turn" if self._manual.add(req) else "manual_turn_dup"

    def _control(self, ctl: CaseControl) -> str:
        conversations = self._conversations.conversations(ctl.engagement_id)
        if ctl.command == ControlCommand.RESUME:
            done = [redraft(self.graph, self._manual, cid) for cid in conversations]
            return f"redrafted:{done.count('awaiting_approval')}"
        cancelled = 0
        for cid in conversations:
            pending = waiting_draft(self.graph, cid)
            if pending is None:
                continue
            # Outcome first: if the cancel then fails, the redelivered command
            # publishes it again (a duplicate) rather than never.
            self._publisher.publish(topics.DRAFT_OUTCOME, DraftOutcome(
                draft_id=pending["draft_id"], conversation_id=cid, outcome="cancelled",
                officer_id=ctl.issued_by, at=self._clock(),
            ))
            cancel_pending(self.graph, cid)
            cancelled += 1
        return f"cancelled:{cancelled}"

    def _decide(self, decision: DraftDecision) -> str:
        outcome = handle_decision(self.graph, decision)
        self._publisher.publish(
            topics.DRAFT_OUTCOME,
            DraftOutcome(
                draft_id=decision.draft_id,
                conversation_id=decision.conversation_id,
                outcome=outcome,
                officer_id=decision.officer_id,
                request_id=request_id_for(decision.draft_id) if outcome == "sent" else None,
                at=self._clock(),
            ),
        )
        return outcome
