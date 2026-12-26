from app.modules.agent.stores import RedisDecoyStore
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


def test_repeated_marked_detail_is_one_match_even_without_identifiers(r, client):
    service, decoys = ProfilingService(r, Index()), RedisDecoyStore(r)
    detail = decoys.assign("conv_a", "TNCCPS/2026/0001", simulated=True).detail.phrase()

    def say(mid, conv, **kw):
        service.handle(topics.MSG_INBOUND, encode(make_msg(mid, f"Are you at {detail}?", conv, **kw)))
        return [decode(f, CorrelationHit) for _, f in r.xrange(topics.CORRELATION_HIT)]

    assert say("m1", "conv_b") == []  # not sent to conv_a yet
    decoys.mark_planted("conv_a", "req_1", T0)
    assert say("m2", "conv_a") == []  # its own chat
    assert say("m3", "conv_c", simulated=False) == []  # real and test chats never match
    first, again = say("m4", "conv_b") and say("m5", "conv_b")
    assert first.hit_id == again.hit_id
    assert (first.a.conversation_id, first.b.conversation_id, first.meaning) == ("conv_a", "conv_b", "same_campaign")
    assert (first.shared[0].type, first.shared[0].value) == ("marked_detail", detail)
    assert "not proof" in first.caveat
    assert {p["conversation_id"]: p["matches"] for p in client.get("/api/suspects").json()} == dict.fromkeys(
        ("conv_a", "conv_b"), [{"hit_id": first.hit_id, "decision": "pending"}])
