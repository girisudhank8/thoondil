import ollama
import pytest

from thoondil_contracts import check_outbound_text
from thoondil_conversation.config import Settings
from thoondil_conversation.drafter import (
    STUB_REPLIES,
    DrafterError,
    OllamaDrafter,
    StubDrafter,
    make_drafter,
    strip_think,
)
from thoondil_conversation.prompts import PERSONA_DEFAULT, build_messages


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
    assert msgs[0] == {"role": "system", "content": PERSONA_DEFAULT}
    assert [m["role"] for m in msgs[1:]] == ["user", "assistant", "assistant"]
    assert [m["content"] for m in msgs[1:]] == ["hi", "who?", "ok"]


def test_persona_forbids_links_and_payment():
    assert "Never include links" in PERSONA_DEFAULT
    assert "Never agree to pay" in PERSONA_DEFAULT


class FakeMessage:
    def __init__(self, content):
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
