from app.modules.profiling.correlate import Index
from app.modules.profiling.service import ProfilingService
from app.schemas import CorrelationHit, MatchDecision, decode, encode, topics

from factories import T0, make_msg


def test_match_reaches_suspect_routes_with_latest_decision(r, client):
    service = ProfilingService(r, Index())
    for mid, conv, text in (("m1", "conv_a", "pay ravi@ybl"), ("m2", "conv_b", "a/c no 123456789012 ravi@ybl"),
                            ("m3", "conv_a", "a/c no 123456789012")):
        service.handle(topics.MSG_INBOUND, encode(make_msg(mid, text, conv)))
    hits = {h.hit_id for h in (decode(f, CorrelationHit) for _, f in r.xrange(topics.CORRELATION_HIT))}
    assert len(hits) == 2  # one for the UPI ID, one for the account

    def decisions():
        return {(m["hit_id"], m["decision"]) for p in client.get("/api/suspects").json() for m in p["matches"]}

    assert decisions() == {(h, "pending") for h in hits}
    for hit_id in hits:
        for verdict in ("rejected", "approved"):
            r.xadd(topics.MATCH_DECISION, encode(MatchDecision(
                hit_id=hit_id, decision=verdict, officer_id="OFC-1", decided_at=T0)))
    assert decisions() == {(h, "approved") for h in hits}
