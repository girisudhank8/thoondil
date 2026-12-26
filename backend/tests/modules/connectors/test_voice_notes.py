"""Voice notes sent to the Telegram bot: kept as received, and turned into text when that is switched on."""

import base64
import json

import httpx
import pytest

from app.config import Settings
from app.modules.connectors.speech import GroqSpeech, make_speech
from app.modules.connectors.telegram import BotApi, TelegramConnector
from app.models.engagement import EngagementRow
from app.schemas import EngagementState, NormalizedMessage, decode, sha256_hex, topics
from factories import T0

ROW = EngagementRow("eng_1", "TNCCPS/2026/0001", EngagementState.ACTIVE, platform="telegram")
AUDIO = b"OggS\0 a voice note"
NOTE = {"voice": {"file_id": "v1", "file_size": len(AUDIO), "mime_type": "audio/ogg", "duration": 4}}


def receive(r, message, *, speech=None, file=AUDIO):
    """One Telegram update through the connector."""
    downloads = []
    updates = [{"update_id": 1, "message": {"message_id": 7, "date": 1766570400, "chat": {"id": 555, "type": "private"},
                                            "from": {"id": 555, "is_bot": False, "first_name": "HR"}, **message}}]

    def telegram(request):
        if request.url.path.startswith("/file/"):
            downloads.append(request.url.path)
            return httpx.Response(200, content=file) if isinstance(file, bytes) else file
        method, body = request.url.path.rsplit("/", 1)[-1], json.loads(request.content or b"{}")
        result = {"getMe": {"id": 99}, "getFile": {"file_path": "voice/f.oga"},
                  "getUpdates": [u for u in updates if u["update_id"] >= body.get("offset", 0)]}[method]
        return httpx.Response(200, json={"ok": True, "result": result})

    api = BotApi("TOKEN", httpx.Client(transport=httpx.MockTransport(telegram)), sleep=lambda s: None)
    TelegramConnector(r, api, ROW, clock=lambda: T0, speech=speech).poll()
    [msg] = [decode(f, NormalizedMessage) for _, f in r.xrange(topics.MSG_INBOUND)]
    return msg, downloads


class Heard:
    model = "whisper-test"

    def __init__(self, text):
        self.text, self.calls = text, []

    def transcribe(self, data, mime):
        self.calls.append((data, mime))
        return self.text


def test_a_voice_note_is_kept_and_written_down(r):
    speech = Heard("Registration fee 500 rupees")
    msg, _ = receive(r, NOTE, speech=speech)
    [att] = msg.attachments
    assert msg.text == ""  # their own text is never made up
    assert (att.type, att.mime, att.sha256) == ("voice", "audio/ogg", sha256_hex(AUDIO))
    assert (att.transcript, att.transcribed_by) == ("Registration fee 500 rupees", "whisper-test")
    assert speech.calls == [(AUDIO, "audio/ogg")]
    store, _, field = att.ref.removeprefix("redis:").rpartition(":")
    assert base64.b64decode(r.hget(store, field)) == AUDIO


def test_without_a_speech_model_the_recording_is_still_kept(r):
    [att] = receive(r, NOTE)[0].attachments
    assert (att.type, att.transcript, att.transcribed_by) == ("voice", None, None)


def test_nothing_heard_leaves_no_transcript(r):
    [att] = receive(r, NOTE, speech=Heard(None))[0].attachments
    assert (att.transcript, att.transcribed_by) == (None, None)


def test_a_recording_that_cannot_be_fetched_does_not_lose_the_message(r):
    msg, _ = receive(r, NOTE, speech=Heard("x"), file=httpx.Response(404))
    assert (msg.message_id, msg.attachments, msg.not_kept) == ("msg_tg_99_555_7", [], ["voice"])


def test_an_audio_file_counts_but_an_unknown_type_is_never_downloaded(r):
    msg, _ = receive(r, {"audio": {**NOTE["voice"], "mime_type": "audio/mpeg"}}, speech=Heard("hello"))
    assert (msg.attachments[0].mime, msg.attachments[0].transcript) == ("audio/mpeg", "hello")
    r.flushall()
    msg, downloads = receive(r, {"audio": {**NOTE["voice"], "mime_type": "text/html"}}, speech=Heard("hello"))
    assert (msg.attachments, msg.not_kept, downloads) == ([], ["voice"], [])
    msg, downloads = receive(r, {"voice": {**NOTE["voice"], "file_size": 11_000_000}}) if r.flushall() else None
    assert (msg.attachments, msg.not_kept, downloads) == ([], ["voice"], [])


# --- the Groq speech model ---

def groq(answer, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return GroqSpeech("whisper-large-v3", "SECRET-KEY", transport=httpx.MockTransport(handler))


def segment(text, no_speech=0.01, logprob=-0.2):
    return {"text": text, "no_speech_prob": no_speech, "avg_logprob": logprob}


def test_the_recording_goes_to_the_speech_model():
    seen = []
    speech = groq(httpx.Response(200, json={"text": "x", "segments": [segment(" Panam"), segment(" anuppunga")]}), seen)
    assert speech.transcribe(AUDIO, "audio/ogg") == "Panam anuppunga"
    [request] = seen
    assert str(request.url) == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert request.headers["authorization"] == "Bearer SECRET-KEY"
    assert AUDIO in request.content and b"whisper-large-v3" in request.content and b'filename="voice.ogg"' in request.content


def test_words_made_up_from_silence_are_dropped():
    answer = httpx.Response(200, json={"text": "x", "segments": [segment(" Thank you.", 0.95, -1.4), segment(" Hello sir")]})
    assert groq(answer).transcribe(AUDIO, "audio/ogg") == "Hello sir"
    silent = httpx.Response(200, json={"text": "x", "segments": [segment(" Thank you.", 0.95, -1.4)]})
    assert groq(silent).transcribe(AUDIO, "audio/ogg") is None


def test_a_very_long_transcript_is_cut():
    assert len(groq(httpx.Response(200, json={"segments": [segment("a" * 9000)]})).transcribe(AUDIO, "audio/ogg")) == 4000


@pytest.mark.parametrize("answer", [
    httpx.Response(429, headers={"retry-after": "9"}), httpx.Response(401, json={"error": "SECRET-KEY"}), httpx.Response(500),
    httpx.Response(200, text="not json"), httpx.Response(200, json=[]), httpx.Response(200, json={"segments": [{"text": None}]}),
    httpx.ReadTimeout("SECRET-KEY")])
def test_a_failure_gives_no_transcript_and_never_logs_the_key(answer, caplog):
    assert groq(answer).transcribe(AUDIO, "audio/ogg") is None
    assert caplog.records and "SECRET-KEY" not in caplog.text


def test_recordings_leave_this_computer_only_when_switched_on(monkeypatch):
    for name in ("SPEECH", "GROQ_API_KEY", "DRAFTER"):
        monkeypatch.delenv(name, raising=False)
    assert make_speech(Settings(_env_file=None, groq_api_key="k", drafter="groq")) is None  # off unless asked for
    assert make_speech(Settings(_env_file=None, groq_api_key="k", speech="groq")).model == "whisper-large-v3"
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        make_speech(Settings(_env_file=None, speech="groq"))
