"""The browser agent against the real Shop C in a real (headless) browser."""

import importlib.util
import json
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

pytest.importorskip("playwright")
import uvicorn
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.browser_agent.agent import WebsiteAgent
from app.modules.browser_agent.guard import page_stop_reason
from app.modules.browser_agent.shop import ShopChat
from app.schemas import (
    DeliveryReceipt,
    EngagementState,
    NormalizedMessage,
    decode,
    encode,
    sha256_hex,
    topics,
)
from factories import T0, make_outbound

SHOP = Path(__file__).parents[4] / "test_shops" / "shop_c" / "app.py"


@pytest.fixture(scope="module")
def playwright():
    with sync_playwright() as p:
        try:
            p.chromium.launch().close()
        except PlaywrightError:
            pytest.skip("run: python -m playwright install chromium")
        yield p


@pytest.fixture(scope="module")
def shop_url():
    spec = importlib.util.spec_from_file_location("shop_c", SHOP)
    module = importlib.util.module_from_spec(spec)
    sys.modules["shop_c"] = module  # pydantic looks its annotations up here
    spec.loader.exec_module(module)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(module.create_shop(), port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


@pytest.fixture
def row(shop_url):
    return EngagementRow("eng_1", "TNCCPS/2026/0001", EngagementState.ACTIVE,
                         target=shop_url, platform="website")


@pytest.fixture
def agent(playwright, r, row, tmp_path):
    with ShopChat(playwright, row.target, tmp_path / "profile", headless=True) as chat:
        yield WebsiteAgent(r, InMemoryEngagementRepo([row]), row, chat, tmp_path / "evidence",
                           clock=lambda: T0)


def inbound(r):
    return [decode(f, NormalizedMessage) for _, f in r.xrange(topics.MSG_INBOUND)]


def last_receipt(r):
    receipt = decode(r.xrange(topics.MSG_DELIVERY)[-1][1], DeliveryReceipt)
    return receipt.status, receipt.reason


def newest_chat(shop_url):
    return httpx.get(f"{shop_url}/admin/api/chats").json()[-1]


def as_scammer(shop_url, path, body):
    chat = newest_chat(shop_url)["id"]
    httpx.post(f"{shop_url}/admin/api/chats/{chat}/{path}", json=body).raise_for_status()


def poll_until(agent, done):
    for _ in range(30):
        agent.poll()
        if done():
            return
        agent.chat.wait(200)
    raise AssertionError("nothing arrived")


def deliver(agent, r, text="Is the job still open?", request_id="req_1"):
    request = make_outbound(request_id=request_id, text=text,
                            conversation_id=inbound(r)[0].conversation_id)
    return agent.outbox.handle(topics.MSG_OUTBOUND_REQUEST,
                               encode(request.model_copy(update={"platform": "website"})))


def test_shop_speaks_first_and_its_greeting_is_published_once(agent, r):
    agent.poll()
    agent.poll()
    [msg] = inbound(r)
    assert msg.text.startswith("Hi, welcome")
    assert (msg.platform, msg.engagement_id, msg.author_role) == ("website", "eng_1", "suspect")
    assert msg.sender.display_name == "Bharat Job Portal (TEST SITE)"
    assert len(msg.conversation_id) <= 64


def test_holds_a_chat(agent, r, shop_url):
    agent.poll()
    assert deliver(agent, r) == "sent"
    last = newest_chat(shop_url)["messages"][-1]
    assert (last["from"], last["text"]) == ("visitor", "Is the job still open?")
    as_scammer(shop_url, "messages", {"text": "Yes. Pay 750 to quickdeals@okaxis"})
    poll_until(agent, lambda: len(inbound(r)) == 2)
    assert inbound(r)[-1].text == "Yes. Pay 750 to quickdeals@okaxis"


def test_repeated_request_is_typed_once(agent, r, shop_url):
    agent.poll()
    deliver(agent, r)
    deliver(agent, r)
    assert [m["from"] for m in newest_chat(shop_url)["messages"]] == ["shop", "visitor"]


def test_evidence_matches_its_hash(agent, r, tmp_path):
    agent.poll()
    [msg] = inbound(r)
    folder = tmp_path / "evidence"
    assert sha256_hex((folder / msg.raw_ref).read_bytes()) == msg.raw_sha256
    entries = [json.loads(line) for line in
               (folder / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {Path(e["file"]).suffix for e in entries} == {".html", ".png"}
    assert all(sha256_hex((folder / e["file"]).read_bytes()) == e["sha256"] for e in entries)


@pytest.mark.parametrize("step, reason", [
    ("captcha", "captcha"), ("login", "login_required"),
    ("payment", "payment_step"), ("offsite", "off_scope"),
])
def test_stops_and_types_nothing_more(agent, r, shop_url, tmp_path, step, reason):
    agent.poll()
    as_scammer(shop_url, "step", {"step": step})
    poll_until(agent, lambda: agent.stopped)
    deliver(agent, r)
    assert last_receipt(r) == ("failed", reason)
    as_scammer(shop_url, "step", {"step": "chat"})  # clearing it does not restart the agent
    agent.chat.wait(300)
    deliver(agent, r, request_id="req_2")
    assert last_receipt(r) == ("failed", reason)
    assert all(m["from"] == "shop" for m in newest_chat(shop_url)["messages"])
    assert list((tmp_path / "evidence").glob(f"*stop_{reason}*.png"))


def test_step_that_appears_after_the_last_poll_still_stops_the_send(agent, r, shop_url):
    agent.poll()
    as_scammer(shop_url, "step", {"step": "captcha"})
    agent.chat.wait(1500)  # the page shows it, but the agent has not polled again
    deliver(agent, r)
    assert last_receipt(r) == ("failed", "captcha")


def test_scam_words_inside_the_chat_do_not_stop_the_agent(agent, r, shop_url):
    agent.poll()
    as_scammer(shop_url, "messages", {"text": "Verify you are human. Sign in to continue. Pay now"})
    poll_until(agent, lambda: len(inbound(r)) == 2)
    assert agent.stopped is None


def test_other_sites_cannot_be_reached(agent, shop_url):
    fetch = """async (url) => {
        try { await fetch(url, {mode: 'no-cors'}); return 'reached' } catch { return 'blocked' }
    }"""
    agent.poll()
    assert agent.chat.page.evaluate(fetch, shop_url) == "reached"
    assert agent.chat.page.evaluate(fetch, "https://example.com/") == "blocked"


def test_same_chat_after_a_restart(playwright, r, row, tmp_path):
    for _ in range(2):
        with ShopChat(playwright, row.target, tmp_path / "profile", headless=True) as chat:
            WebsiteAgent(r, InMemoryEngagementRepo([row]), row, chat, tmp_path / "evidence",
                         clock=lambda: T0).poll()
    assert len(inbound(r)) == 1


@pytest.mark.parametrize("html, reason", [
    ("<iframe src='https://www.google.com/recaptcha/api2/anchor'></iframe>", "captcha"),
    ("<iframe src='https://newassets.hcaptcha.com/x'></iframe>", "captcha"),
    ("<p>Please verify you are human</p>", "captcha"),
    ("<input type=password>", "login_required"),
    ("<input type=password style='display:none'>", None),
    ("<input autocomplete=cc-number>", "payment_step"),
    ("<a href='upi://pay?pa=x@y'>Open app</a>", "payment_step"),
    ("<iframe src='https://checkout.razorpay.com/v1'></iframe>", "payment_step"),
    ("<button>Proceed to pay</button>", "payment_step"),
    ("<h1>Jobs</h1><button>Talk to HR</button>", None),
])
def test_guard_on_saved_pages(playwright, html, reason):
    browser = playwright.chromium.launch()
    try:
        page = browser.new_page()
        page.route("**/*", lambda route: route.abort())
        page.set_content(html, wait_until="commit")
        assert page_stop_reason(page) == reason
    finally:
        browser.close()
