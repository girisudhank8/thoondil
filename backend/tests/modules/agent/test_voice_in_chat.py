"""What a voice note does once it is on the stream: read by the officer, the agent and the rules."""

import base64
import io
import zipfile

import pytest

from app.modules.agent.attachments import VOICE, for_model, for_officer
from app.modules.agent.evidence import check_pack, make_pack
from app.modules.agent.gang_roles import gangs
from app.modules.agent.planner import plan_turn
from app.modules.agent.prompts import reply_language
from app.modules.agent.views import conversations, transcript
from app.modules.profiling.correlate import Index
from app.modules.profiling.service import ProfilingService
from app.schemas import CorrelationHit, IndicatorsExtracted, decode, encode, topics
from factories import T0, make_msg, make_voice, xadd

SAID = "Registration fee 500 rupees, call me on 9876543210"


def turn(text):
    return {"role": "suspect", "text": text, "message_id": "m"}


def test_the_officer_is_told_that_software_wrote_it_down():
    [line] = for_officer(make_msg(text="", attachments=[make_voice(SAID)]))
    assert SAID in line and "software" in line
    [line] = for_officer(make_msg(text="", attachments=[make_voice()]))
    assert "not written down" in line


def test_the_agent_reads_what_was_said():
    assert for_model(make_msg(text="", attachments=[make_voice(SAID)])) == f"[sent a voice note] {SAID}"
    assert for_model(make_msg(text="", attachments=[make_voice()])) == "[sent a voice note]"


def test_a_voice_note_does_not_change_the_script_the_agent_writes_in():
    """The speech model writes Tamil speech in Tamil script, even when they type Tamil in English letters."""
    spoken = turn(for_model(make_msg(text="", attachments=[make_voice("பணம் அனுப்புங்க")])))
    assert reply_language([turn("Part time velai iruku, panam varum"), spoken]) == "tanglish"
    assert reply_language([spoken]) == "tamil"  # nothing typed yet, so speech decides


def details(r, *messages):
    service = ProfilingService(r, Index())
    for msg in messages:
        xadd(r, topics.MSG_INBOUND, msg)
        service.handle(topics.MSG_INBOUND, encode(msg))
    return [i for _, f in r.xrange(topics.INDICATORS_EXTRACTED) for i in decode(f, IndicatorsExtracted).indicators]


def test_a_number_in_a_voice_note_is_found_and_matched(r):
    voice = make_voice("After payment call me on 9876543210")
    found, _ = details(r, make_msg("m1", "", "a", attachments=[voice]), make_msg("m2", "Call 9876543210", "b"))
    assert (found.type, found.span, found.detector) == ("phone", None, "voice.phone")
    assert found.source_sha256 == voice.sha256
    assert found.confidence == 0.6  # software can mishear
    [hit] = [decode(f, CorrelationHit) for _, f in r.xrange(topics.CORRELATION_HIT)]
    assert hit.shared[0].type == "phone"
    assert (hit.strength, hit.score) == ("weak", 0.6)
    assert "voice note" in hit.caveat and "Listen" in hit.caveat


def test_a_number_also_typed_is_not_doubted(r):
    details(r, make_msg("m1", "9876543210", "a", attachments=[make_voice("Call me on 9876543210")]), make_msg("m2", "Call 9876543210", "b"))
    [hit] = [decode(f, CorrelationHit) for _, f in r.xrange(topics.CORRELATION_HIT)]
    assert (hit.strength, hit.score) == ("exact", 0.9)


@pytest.mark.parametrize("heard", [
    "Please pay to quick deals at okaxis",  # what Whisper wrote for quickdeals@okaxis: the ID would be deals@okaxis
    "Pay to quickdeals@okaxis", "Mail me at raj kumar@gmail.com", "See growfast earn.com"])
def test_a_spoken_name_never_becomes_an_id(r, heard):
    """The wrong ID could belong to someone who has nothing to do with this."""
    assert details(r, make_msg("m1", "", "a", attachments=[make_voice(heard)])) == []


def test_the_agent_asks_them_to_type_what_nobody_wrote_down():
    _, plan = plan_turn([turn("Part time velai iruku, panam varum"), turn(for_model(make_msg(text="", attachments=[make_voice()])))], ["operator_names"])
    assert "type" in plan.guidance and "voice note" in plan.reason
    _, plan = plan_turn([turn(f"{VOICE} Part time velai iruku")], ["operator_names"])
    assert plan.action == "ask"
    _, plan = plan_turn([turn("Send me the OTP"), turn(VOICE)], ["operator_names"])
    assert plan.action == "deflect"  # a risky request still comes first


def test_a_voice_note_counts_for_the_role_of_an_account(r):
    xadd(r, topics.MSG_INBOUND, make_msg(text="", attachments=[make_voice("You will be arrested today")]))
    assert gangs(r)[0].accounts[0].evidence["threatens"][0].quote == "You will be arrested today"


def test_the_transcript_view_says_where_to_listen(r):
    xadd(r, topics.MSG_INBOUND, make_msg(text="", attachments=[make_voice(SAID)]))
    inbound = [("1-0", make_msg(text="", attachments=[make_voice(SAID)]))]
    [item] = transcript("conv_1", inbound, [])
    assert item.voice == [make_voice(SAID).sha256]
    assert SAID in conversations(inbound, {}, [])[0].last_text


def test_the_recording_is_in_the_evidence_pack(r):
    voice = make_voice(SAID)
    r.hset("raw:telegram:files", voice.sha256, base64.b64encode(b"OggS voice").decode())
    msg = make_msg(text="", attachments=[voice])
    xadd(r, topics.MSG_INBOUND, msg)
    ProfilingService(r, Index()).handle(topics.MSG_INBOUND, encode(msg))
    pack = make_pack(r, "conv_1", officer_id="OFC-1", at=T0)
    with zipfile.ZipFile(io.BytesIO(pack.data)) as z:
        assert z.read(f"originals/{voice.sha256}.ogg") == b"OggS voice"
        report = "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".html"))
    assert SAID in report and "Heard in a voice note" in report
    assert check_pack(r, pack.data).status == "intact"


@pytest.mark.parametrize("stored, status", [(True, 200), (False, 404)])
def test_the_officer_can_listen(client, r, stored, status):
    voice = make_voice(SAID)
    if stored:
        r.hset("raw:telegram:files", voice.sha256, base64.b64encode(b"OggS voice").decode())
    xadd(r, topics.MSG_INBOUND, make_msg(text="", attachments=[voice]))
    resp = client.get(f"/api/conversations/conv_1/voice/{voice.sha256}")
    assert resp.status_code == status
    if stored:
        assert (resp.content, resp.headers["content-type"], resp.headers["x-content-type-options"]) == (b"OggS voice", "audio/ogg", "nosniff")
    assert client.get(f"/api/conversations/other/voice/{voice.sha256}").status_code == 404
