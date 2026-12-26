"""Module 3 on the streams: ``msg.inbound`` in, ``indicators.extracted`` and ``correlation.hit`` out."""

from __future__ import annotations

from collections.abc import Mapping

import redis

from app.modules.agent.stores import RedisDecoyStore
from app.modules.agent.views import read_topic
from app.modules.profiling.correlate import DETAIL_CAVEAT, Hit, Index, make_hit
from app.modules.profiling.extract import extract
from app.schemas import (
    CorrelationHit,
    Endpoint,
    Indicator,
    IndicatorsExtracted,
    NormalizedMessage,
    SharedItem,
    decode,
    encode,
    sha256_hex,
    topics,
)

MEANING = {"upi_id": ("same_payee", 0.95), "phone": ("same_channel", 0.9),
           "bank_account": ("same_payee", 0.95), "email": ("same_channel", 0.9), "url": ("same_service", 0.7),
           "marked_detail": ("same_campaign", 0.8)}


class ProfilingService:
    def __init__(self, r: redis.Redis, index: Index) -> None:
        self._r = r
        self._index = index
        self._decoys = RedisDecoyStore(r)

    def handle(self, stream: str, fields: Mapping) -> str:
        msg = decode(fields, NormalizedMessage)
        if msg.direction != "inbound" or msg.author_role != "suspect" or msg.case_ref is None:
            return "ignored"
        ids = dict(case_ref=msg.case_ref, conversation_id=msg.conversation_id)
        indicators = [Indicator(
            # built from the message and the place in it, so a repeat gets the same ID
            indicator_id="ind_" + sha256_hex(f"{msg.message_id}|{f.type}|{f.span[0]}|{f.value_norm}")[:32],
            source_message_id=msg.message_id, source_sha256=sha256_hex(msg.text), type=f.type,
            value=f.value, value_norm=f.value_norm, cls=f.cls, span=f.span, detector=f"regex.{f.type}",
            valid_format=True, confidence=0.9 if f.cls == "observed" else 0.6, pass_="detectors", **ids,
        ) for f in extract(msg.text)]
        if indicators:
            self._r.xadd(topics.INDICATORS_EXTRACTED, encode(IndicatorsExtracted(
                message_id=msg.message_id, pass_="detectors", indicators=indicators, **ids)))
        hits = {h.hit_id: h for ind in indicators for h in self._index.add(
            msg.conversation_id, ind.type, ind.value_norm, msg.simulated)}
        # A repeated marked detail is a match but no indicator: we made it up, the suspect did not reveal it.
        for decoy in self._decoys.repeated_in(msg.text, msg.conversation_id, simulated=msg.simulated):
            hit = make_hit(msg.conversation_id, decoy.conversation_id, "marked_detail", decoy.detail.phrase(),
                           msg.simulated, "strong", DETAIL_CAVEAT)
            hits[hit.hit_id] = hit
        for hit in hits.values():
            self._r.xadd(topics.CORRELATION_HIT, encode(self._wire(hit, msg.case_ref)))
        return f"extracted:{len(indicators)} hits:{len(hits)}"

    def _wire(self, hit: Hit, case_ref: str) -> CorrelationHit:
        # shortcut: rereads both streams for each hit, index them once a case has thousands of messages
        accounts: dict[str, str] = {}
        for _, m in read_topic(self._r, topics.MSG_INBOUND, NormalizedMessage):
            if m.author_role == "suspect":
                accounts.setdefault(m.conversation_id, m.sender.display_name or m.sender.handle
                                    or m.sender.platform_user_id)
        shared = dict.fromkeys(
            i.indicator_id for _, e in read_topic(self._r, topics.INDICATORS_EXTRACTED, IndicatorsExtracted)
            for i in e.indicators if i.conversation_id in hit.conversations
            and (i.type, i.value_norm) == (hit.type, hit.value_norm))
        meaning, score = MEANING[hit.type]
        a, b = (Endpoint(conversation_id=c, account=accounts.get(c, c)) for c in hit.conversations)
        return CorrelationHit(
            hit_id=hit.hit_id, case_ref=case_ref, a=a, b=b, meaning=meaning, score=score,
            strength="weak" if hit.strength == "weak" else "exact", caveat=hit.caveat,
            shared=[SharedItem(type=hit.type, value=hit.value_norm, indicator_ids=list(shared),
                               specificity=score)])
