"""/api/dashboard/evidence: make a pack, list the packs made, check a file."""

import pytest

from app.schemas import topics
from factories import make_msg, xadd

BASE = "/api/dashboard/evidence"


@pytest.fixture
def signed_in(client, monkeypatch):
    monkeypatch.setenv("DASHBOARD_ACCESS_CODE", "code")
    assert client.post("/api/dashboard/session", json={"officer_id": "OFC-1", "access_code": "code"}).status_code == 200
    return client


def test_make_download_and_check(signed_in, r):
    xadd(r, topics.MSG_INBOUND, make_msg())
    made = signed_in.post(f"{BASE}/conversations/conv_1")
    assert made.status_code == 200
    assert made.headers["content-type"] == "application/zip"
    assert made.headers["content-disposition"].startswith('attachment; filename="evidence-')
    [listed] = signed_in.get(BASE).json()
    assert (listed["conversation_id"], listed["created_by"]) == ("conv_1", "OFC-1")
    checked = signed_in.post(f"{BASE}/check", content=made.content).json()
    assert checked["status"] == "intact"
    assert checked["pack"]["pack_id"] == listed["pack_id"]


def test_unknown_conversation_is_404(signed_in):
    assert signed_in.post(f"{BASE}/conversations/nope").status_code == 404


def test_a_file_that_is_not_a_pack_is_422(signed_in):
    resp = signed_in.post(f"{BASE}/check", content=b"hello")
    assert resp.status_code == 422
    assert "pack" in resp.json()["detail"]


def test_an_oversized_upload_is_refused(signed_in, monkeypatch):
    monkeypatch.setattr("app.api.evidence.MAX_UPLOAD", 10)
    assert signed_in.post(f"{BASE}/check", content=b"x" * 11).status_code == 413


@pytest.mark.parametrize("method, path", [("get", ""), ("post", "/conversations/conv_1"), ("post", "/check")])
def test_every_route_needs_the_sign_in(client, method, path):
    assert getattr(client, method)(BASE + path).status_code == 401
