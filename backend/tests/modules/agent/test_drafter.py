import ollama
import pytest

from app.schemas import check_outbound_text
from app.config import Settings
from app.modules.agent.drafter import (
    STUB_REPLIES,
    DrafterError,
    OllamaDrafter,
    StubDrafter,
    make_drafter,
    strip_think,
)
from app.modules.agent.drafter import phone_text
from app.modules.agent.prompts import PERSONA_DEFAULT, build_messages


def suspect(n):
    return [{"role": "suspect", "text": f"m{i}", "message_id": f"msg_{i}"} for i in range(n)]


def test_stub_cycles_replies():
    stub = StubDrafter()
    assert stub.model_name == "stub"
    assert [stub.draft(suspect(n)) for n in (1, 2, 3, 4, 5)] == [*STUB_REPLIES, STUB_REPLIES[0]]
    stub.check_ready()


def test_stub_counts_only_suspect_turns():
    turns = suspect(1) + [{"role": "ai", "text": "x", "message_id": "req_1"}] + suspect(1)
    assert StubDrafter().draft(turns) == STUB_REPLIES[1]


def test_stub_passes_content_rule():
    assert all(check_outbound_text(reply).verdict == "send" for reply in STUB_REPLIES)


def test_strip_think():
    assert strip_think("<think>plan</think>\n  Hello sis ") == "Hello sis"
    assert strip_think("<think>never closed... Hello") == ""
    assert strip_think("Plain reply") == "Plain reply"
    assert strip_think("<think>a</think>One<think>b</think> two") == "One two"


def test_build_messages_roles():
    turns = [
        {"role": "suspect", "text": "hi", "message_id": "m1"},
        {"role": "ai", "text": "who?", "message_id": "r1"},
        {"role": "investigator", "text": "ok", "message_id": "r2"},
    ]
    msgs = build_messages(turns, PERSONA_DEFAULT)
    assert msgs[0]["role"] == "system" and msgs[0]["content"].startswith(PERSONA_DEFAULT)
    # messages in a row from one side are joined: Qwen answered nothing to two user messages
    assert msgs[1:] == [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "who?\nok"}]


def test_persona_forbids_links_and_payment():
    assert "Never include links" in PERSONA_DEFAULT
    assert "Never agree to pay" in PERSONA_DEFAULT


class FakeMessage:
    def __init__(self, content, done_reason="stop"):
        self.done_reason = done_reason
        self.message = type("M", (), {"content": content})()


def test_ollama_drafter_wraps_errors(monkeypatch):
    def boom(self, *a, **kw):
        raise ConnectionError("refused")

    monkeypatch.setattr(ollama.Client, "chat", boom)
    with pytest.raises(DrafterError):
        OllamaDrafter("qwen3:8b", "http://127.0.0.1:9", 1).draft(suspect(1))


def test_ollama_drafter_rejects_empty(monkeypatch):
    monkeypatch.setattr(ollama.Client, "chat", lambda self, *a, **kw: FakeMessage("<think>x</think>  "))
    with pytest.raises(DrafterError):
        OllamaDrafter("qwen3:8b", "http://127.0.0.1:9", 1).draft(suspect(1))


def test_ollama_drafter_rejects_a_reply_that_was_cut_off(monkeypatch):
    monkeypatch.setattr(ollama.Client, "chat", lambda self, *a, **kw: FakeMessage("Okay, the user is", "length"))
    with pytest.raises(DrafterError, match="cut off"):
        OllamaDrafter("qwen3:8b", "http://127.0.0.1:9", 1).draft(suspect(1))


def test_ollama_drafter_passes_think_false(monkeypatch):
    seen = {}

    def chat(self, *args, **kwargs):
        seen.update(kwargs)
        return FakeMessage("<think>hmm</think>Yaaru neenga?")

    monkeypatch.setattr(ollama.Client, "chat", chat)
    drafter = OllamaDrafter("qwen3:8b", "http://127.0.0.1:9", 1)
    assert drafter.model_name == "qwen3:8b"
    assert drafter.draft(suspect(1)) == "Yaaru neenga?"
    assert seen["think"] is False
    assert seen["options"]["num_predict"] == 256
    assert seen["model"] == "qwen3:8b"
    assert seen["messages"][0]["role"] == "system"


def test_ollama_check_ready_explains(monkeypatch):
    def show(self, model):
        raise ConnectionError("refused")

    monkeypatch.setattr(ollama.Client, "show", show)
    with pytest.raises(DrafterError, match="docker compose --profile llm up -d"):
        OllamaDrafter("qwen3:8b", "http://127.0.0.1:9", 1).check_ready()


def test_make_drafter_selects_by_setting():
    assert isinstance(make_drafter(Settings(drafter="stub", _env_file=None)), StubDrafter)
    d = make_drafter(Settings(drafter="ollama", llm_model="qwen3:4b", _env_file=None))
    assert isinstance(d, OllamaDrafter) and d.model_name == "qwen3:4b"


def test_settings_read_env(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "qwen3:4b")
    monkeypatch.setenv("DRAFTER", "stub")
    s = Settings(_env_file=None)
    assert s.llm_model == "qwen3:4b" and s.drafter == "stub"


def test_replies_look_typed_on_a_phone():
    assert phone_text("I\u2019m busy\u2014who is this?") == "I'm busy, who is this?"
    assert phone_text("Seri \u2013 enna velai?") == "Seri, enna velai?"
    assert phone_text("\u201cWait\u2026\u201d") == '"Wait..."'
    assert phone_text("part-time velai 9-5") == "part-time velai 9-5"


def test_a_reply_that_says_everything_twice_is_cut_to_once():
    once = "Neenga yaaru? Ippo bus stand kitta iruken, konjam busy."
    assert phone_text(once + once) == once
    assert phone_text(f"{once} {once}") == phone_text(f"{once}\n\n{once}") == once
    assert phone_text("ok ok") == "ok ok" and phone_text("haha haha") == "haha haha"
    assert phone_text(f"{once} Seri?") == f"{once} Seri?"
