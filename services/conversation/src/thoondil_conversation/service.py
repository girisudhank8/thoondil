"""Routes the agent's input streams to the graph and the stores.

The runner hands every stream entry to ``ConversationService.handle``; the
returned string is only logged. A ``ContractError`` (bad payload) propagates so
the runner dead-letters the entry.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime

from langgraph.graph.state import CompiledStateGraph

from thoondil_contracts import (
    DraftDecision,
    DraftOutcome,
    IndicatorsExtracted,
    PlatformCapability,
    decode,
    topics,
)
from thoondil_conversation.graph import (
    handle_decision,
    handle_inbound,
    request_id_for,
    utcnow,
)
from thoondil_conversation.ports import Publisher
from thoondil_conversation.stores import CapabilityStore, LedgerStore


class ConversationService:
    def __init__(
        self,
        graph: CompiledStateGraph,
        publisher: Publisher,
        ledger: LedgerStore | None = None,
        capabilities: CapabilityStore | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.graph = graph
        self._publisher = publisher
        self._ledger = ledger
        self._capabilities = capabilities
        self._clock = clock
        # Store updates come first: the runner handles a batch stream by stream in
        # this order, so a draft in the same batch already sees them.
        streams = []
        if ledger is not None:
            streams.append(topics.INDICATORS_EXTRACTED)
        if capabilities is not None:
            streams.append(topics.PLATFORM_CAPABILITY)
        self.streams: tuple[str, ...] = (*streams, topics.MSG_INBOUND, topics.DRAFT_DECISION)

    def handle(self, stream: str, fields: Mapping) -> str:
        model = decode(fields, topics.TOPIC_MODEL[stream])
        if stream == topics.MSG_INBOUND:
            return handle_inbound(self.graph, model)
        if stream == topics.DRAFT_DECISION:
            return self._decide(model)
        if stream == topics.INDICATORS_EXTRACTED and self._ledger is not None:
            return self._indicators(model)
        if stream == topics.PLATFORM_CAPABILITY and self._capabilities is not None:
            return self._capability(model)
        raise ValueError(f"no handler for stream {stream!r}")

    def _indicators(self, ev: IndicatorsExtracted) -> str:
        return f"ledger+{self._ledger.add(ev)}"

    def _capability(self, cap: PlatformCapability) -> str:
        return "capability" if self._capabilities.put(cap) else "capability_stale"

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
