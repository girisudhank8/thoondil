"""Suspect profiles (Module 3): what each conversation has revealed, and its matches."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import Console, get_console
from app.modules.agent.views import read_topic
from app.schemas import CorrelationHit, IndicatorsExtracted, MatchDecision, topics

router = APIRouter(prefix="/api/suspects", tags=["suspects"])


@router.get("")
def list_suspects(c: Annotated[Console, Depends(get_console)]) -> list[dict[str, Any]]:
    values: dict[str, dict[str, set[str]]] = {}
    for _, event in read_topic(c.r, topics.INDICATORS_EXTRACTED, IndicatorsExtracted):
        for ind in event.indicators:
            values.setdefault(ind.conversation_id, {}).setdefault(ind.type, set()).add(ind.value_norm)
    hits = {h.hit_id: h for _, h in read_topic(c.r, topics.CORRELATION_HIT, CorrelationHit)}
    for h in hits.values():  # a repeated marked detail links chats that may have no identifiers
        for end in (h.a, h.b):
            values.setdefault(end.conversation_id, {})
    # the newest decision for a hit wins; the hit itself is never rewritten
    decided = {d.hit_id: d.decision for _, d in read_topic(c.r, topics.MATCH_DECISION, MatchDecision)}
    return [{
        "conversation_id": cid,
        "values": {kind: sorted(v) for kind, v in sorted(found.items())},
        "matches": [{"hit_id": hid, "decision": decided.get(hid, h.decision)}
                    for hid, h in sorted(hits.items())
                    if cid in (h.a.conversation_id, h.b.conversation_id)],
    } for cid, found in sorted(values.items())]
