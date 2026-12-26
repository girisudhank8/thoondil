"""GroqDrafter against a fake HTTP transport: no network and no real key."""

import json

import httpx
import pytest

from app.config import Settings
from app.modules.agent.cli import build_parser
from app.modules.agent.drafter import DrafterError, GroqDrafter, make_drafter
from app.modules.agent.personas import persona_prompt

MODEL = "openai/gpt-oss-120b"
KEY = "test-key-not-real"
TURNS = [{"role": "suspect", "text": "Sis, task complete pannunga", "message_id": "msg_1"}]


def groq(handler, *, key=KEY, model=MODEL, sleeps=None):
    return GroqDrafter(model, key, 5, transport=httpx.MockTransport(handler),
                       sleep=(sleeps if sleeps is not None else []).append)


def reply(text, finish="stop"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": finish}]})


def test_sends_persona_turns_and_bearer_key():
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), auth=request.headers["authorization"], body=json.loads(request.content))
        return reply("  Enna task sis?  ")

    drafter = groq(handler)
    assert drafter.draft(TURNS, ["payment_identifier"], "student") == "Enna task sis?"
    assert drafter.model_name == MODEL
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["auth"] == f"Bearer {KEY}"
    body = seen["body"]
    assert body["model"] == MODEL
    assert body["messages"][0]["role"] == "system"
    assert body["messages"][0]["content"].startswith(persona_prompt("student"))
    assert "UPI ID" in body["messages"][0]["content"]
    assert body["messages"][1] == {"role": "user", "content": "Sis, task complete pannunga"}


@pytest.mark.parametrize("model, expected", [
    ("openai/gpt-oss-120b", {"reasoning_effort": "low", "include_reasoning": False}),
    ("qwen/qwen3.8-27b", {"reasoning_effort": "none"}),
    ("some/other-model", {}),
])
def test_reasoning_is_kept_small_and_out_of_the_reply(model, expected):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return reply("ok")

    groq(handler, model=model).draft(TURNS)
    assert {k: v for k, v in seen.items() if "reasoning" in k} == expected


def test_short_rate_limit_waits_then_retries():
    answers = [httpx.Response(429, headers={"retry-after": "3"}), reply("Yaaru neenga?")]
    sleeps = []
    assert groq(lambda _: answers.pop(0), sleeps=sleeps).draft(TURNS) == "Yaaru neenga?"
    assert sleeps == [3.0]


def test_long_rate_limit_fails_without_waiting():
    sleeps = []
    with pytest.raises(DrafterError, match="rate limit") as err:
        groq(lambda _: httpx.Response(429, headers={"retry-after": "3600"}), sleeps=sleeps).draft(TURNS)
    assert sleeps == [] and err.value.retry_after_s == 3600


def test_live_agent_never_waits_out_a_limit_itself(monkeypatch):
    # The runner retries the message later; waiting here would hold up every approval.
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    settings, sleeps = Settings(_env_file=None, drafter="groq"), []
    limited = httpx.MockTransport(lambda _: httpx.Response(429, headers={"retry-after": "7"}))
    drafter = make_drafter(settings, wait_out_limits=False)
    drafter._client, drafter._sleep = httpx.Client(transport=limited), sleeps.append
    with pytest.raises(DrafterError) as err:
        drafter.draft(TURNS)
    assert sleeps == [] and err.value.retry_after_s == 7


def test_repeated_rate_limit_gives_up():
    sleeps = []
    with pytest.raises(DrafterError, match="rate limit"):
        groq(lambda _: httpx.Response(429, headers={"retry-after": "1"}), sleeps=sleeps).draft(TURNS)
    assert sleeps == [1.0, 1.0]


@pytest.mark.parametrize("response", [
    httpx.Response(500, text="oops"),
    httpx.Response(200, text="not json"),
    httpx.Response(200, json={"choices": []}),
    httpx.Response(200, json={"choices": [{"message": {"content": None}, "finish_reason": "stop"}]}),
    httpx.Response(200, json={"choices": [{"message": {"content": "cut off mid"}, "finish_reason": "length"}]}),
])
def test_bad_answers_are_drafter_errors(response):
    with pytest.raises(DrafterError):
        groq(lambda _: response).draft(TURNS)


def test_network_failure_is_a_drafter_error():
    def handler(request):
        raise httpx.ConnectError("no internet")

    with pytest.raises(DrafterError, match="no internet"):
        groq(handler).draft(TURNS)


def test_errors_never_contain_the_key():
    with pytest.raises(DrafterError) as err:
        groq(lambda _: httpx.Response(401, text=f"bad key {KEY}")).draft(TURNS)
    assert KEY not in str(err.value) and "GROQ_API_KEY" in str(err.value)


def models(*ids):
    return httpx.Response(200, json={"data": [{"id": i} for i in ids]})


def test_check_ready():
    groq(lambda _: models(MODEL, "x")).check_ready()
    with pytest.raises(DrafterError, match="GROQ_MODEL"):
        groq(lambda _: models("x")).check_ready()
    with pytest.raises(DrafterError, match="GROQ_API_KEY"):
        groq(lambda _: httpx.Response(401)).check_ready()


def test_check_ready_without_a_key_makes_no_request():
    def handler(request):
        raise AssertionError("no request expected")

    with pytest.raises(DrafterError, match="GROQ_API_KEY"):
        groq(handler, key="").check_ready()


def test_settings_select_groq(monkeypatch):
    monkeypatch.setenv("DRAFTER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    settings = Settings(_env_file=None)
    assert KEY not in repr(settings)
    drafter = make_drafter(settings)
    assert isinstance(drafter, GroqDrafter) and drafter.model_name == MODEL
    assert build_parser().parse_args(["eval", "--drafter", "groq"]).drafter == "groq"


def test_complete_sends_plain_messages_for_the_simulated_scammer():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return reply("Seri sis")

    messages = [{"role": "system", "content": "Reword"}, {"role": "user", "content": "line"}]
    assert groq(handler).complete(messages) == "Seri sis" and seen["messages"] == messages
