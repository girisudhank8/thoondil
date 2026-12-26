"""Builders for contract objects used across the conversation tests."""

from datetime import datetime, timedelta, timezone

from app.schemas import (
    DraftDecision,
    DraftPending,
    NormalizedMessage,
    OutboundRequest,
    Sender,
    check_outbound_text,
    encode,
    sha256_hex,
)

T0 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def make_msg(message_id="msg_1", text="Hi sis, job iruku", conversation_id="conv_1",
             engagement_id="eng_1", case_ref="TNCCPS/2026/0001", **kw) -> NormalizedMessage:
    base = dict(
        message_id=message_id, case_ref=case_ref, engagement_id=engagement_id,
        conversation_id=conversation_id, platform="simulator", account_id="acct_sim",
        direction="inbound", author_role="suspect",
        sender=Sender(platform_user_id=conversation_id), received_at=T0, text=text,
        simulated=True,
    )
    base.update(kw)
    return NormalizedMessage(**base)


def make_draft(draft_id="drf_1", conversation_id="conv_1", text="Enna velai sis?",
               engagement_id="eng_1", **kw) -> DraftPending:
    check = check_outbound_text(text)
    base = dict(
        draft_id=draft_id, case_ref="TNCCPS/2026/0001", engagement_id=engagement_id,
        conversation_id=conversation_id, in_reply_to_message_id="msg_1", text=text,
        text_sha256=sha256_hex(text), policy_verdict=check.verdict,
        policy_reasons=list(check.reasons), model="stub", created_at=T0,
    )
    base.update(kw)
    return DraftPending(**base)


def make_decision(draft_id="drf_1", conversation_id="conv_1", action="approve",
                  officer_id="OFC-1", **kw) -> DraftDecision:
    base = dict(draft_id=draft_id, conversation_id=conversation_id, action=action,
                officer_id=officer_id, decided_at=T0)
    base.update(kw)
    return DraftDecision(**base)


def make_outbound(request_id="req_1", conversation_id="conv_1", text="Enna velai sis?",
                  approved_by="OFC-1", minutes=1) -> OutboundRequest:
    return OutboundRequest(
        request_id=request_id, case_ref="TNCCPS/2026/0001", engagement_id="eng_1",
        conversation_id=conversation_id, platform="simulator", text=text,
        not_before=T0 + timedelta(minutes=minutes),
        origin="ai_approved", decision_trace_id="drf_1", approved_by=approved_by,
        policy_verdict="send",
    )


def xadd(r, topic, model) -> str:
    return r.xadd(topic, encode(model))


def make_indicators(items, conversation_id="conv_1", message_id="msg_1", pass_="detectors"):
    """``items``: (indicator_id, type, value) or (indicator_id, type, value, cls) tuples."""
    from app.schemas import Indicator, IndicatorsExtracted

    inds = []
    for item in items:
        ind_id, typ, value, *rest = item
        inds.append(Indicator(
            indicator_id=ind_id, case_ref="TNCCPS/2026/0001", conversation_id=conversation_id,
            source_message_id=message_id, source_sha256=sha256_hex("x"), type=typ, value=value,
            value_norm=value.lower(), cls=rest[0] if rest else "observed", detector="test",
            valid_format=True, confidence=0.9, pass_=pass_,
        ))
    return IndicatorsExtracted(message_id=message_id, case_ref="TNCCPS/2026/0001",
                               conversation_id=conversation_id, pass_=pass_, indicators=inds)


def make_capability(conversation_id="conv_1", observed_minutes=0, closes_in_minutes=None, **kw):
    from app.schemas import PlatformCapability

    base = dict(conversation_id=conversation_id, platform="whatsapp", can_send_free_text=True,
                observed_at=T0 + timedelta(minutes=observed_minutes),
                window_closes_at=None if closes_in_minutes is None
                else T0 + timedelta(minutes=closes_in_minutes))
    base.update(kw)
    return PlatformCapability(**base)


def make_lesson(id="les_1", better="Bro, vera number irukka? Idhu busy ah varudhu", status="active", **kw):
    from app.modules.agent.lessons import Lesson, Situation

    situation = Situation(action="ask", objective="alternate_contact", scam_type="task_job", language="tanglish")
    return Lesson(**{**dict(lesson_id=id, situation=situation, draft="Vera number irukka?", better=better, note=None,
                            officer_id="OFC-1", simulated=True, created_at=T0, status=status), **kw})


def make_photo(*qr, data=b"picture"):
    """A photo attachment; ``qr`` is the text of the codes in it."""
    from app.schemas import Attachment

    digest = sha256_hex(data)
    return Attachment(type="photo", mime="image/jpeg", size=len(data), ref=f"redis:raw:telegram:files:{digest}",
                      sha256=digest, qr=list(qr))


def make_voice(transcript=None, data=b"OggS voice", **kw):
    """A voice note; ``transcript`` is what the speech model heard."""
    from app.schemas import Attachment

    digest = sha256_hex(data)
    return Attachment(**{**dict(type="voice", mime="audio/ogg", size=len(data), ref=f"redis:raw:telegram:files:{digest}",
                                sha256=digest, transcript=transcript, transcribed_by="whisper" if transcript else None), **kw})
