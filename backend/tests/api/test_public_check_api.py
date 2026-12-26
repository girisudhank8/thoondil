"""The public check runs without sign-in, so it must not know anything about a case."""

import inspect

import pytest
from fastapi.testclient import TestClient

from app import public
from app.api import check
from app.schemas import topics
from factories import make_indicators, make_msg, xadd

MESSAGE = {"text": "Part time job. Registration fee 500, pay to quickdeals@okaxis"}


@pytest.fixture
def site(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "check.html").write_text("<h1>Is this a scam?</h1>", encoding="utf-8")
    (tmp_path / "index.html").write_text("dashboard", encoding="utf-8")
    (tmp_path / "assets" / "check.js").write_text("1", encoding="utf-8")
    return TestClient(public.create_public_app(tmp_path))


def test_check_without_signing_in(client):
    resp = client.post("/api/check", json=MESSAGE)
    assert resp.status_code == 200
    assert (resp.json()["verdict"], resp.json()["scam_type"]) == ("danger", "task_job")


def test_the_answer_is_the_same_for_an_id_from_a_case(client, r):
    before = client.post("/api/check", json=MESSAGE).json()
    xadd(r, topics.MSG_INBOUND, make_msg(text=MESSAGE["text"]))
    xadd(r, topics.INDICATORS_EXTRACTED, make_indicators([("i1", "upi_id", "quickdeals@okaxis")]))
    keys = set(r.keys())
    assert client.post("/api/check", json=MESSAGE).json() == before
    assert set(r.keys()) == keys  # and the message is not kept


def test_the_route_is_given_no_access_to_case_data():
    assert list(inspect.signature(check.check).parameters) == ["body"]


@pytest.mark.parametrize("text", ["", "   ", "x" * 3001])
def test_empty_or_endless_text_is_422(client, text):
    assert client.post("/api/check", json={"text": text}).status_code == 422


def test_the_public_site_serves_the_check_and_nothing_else(site):
    assert "Is this a scam?" in site.get("/").text
    assert site.post("/api/check", json=MESSAGE).json()["verdict"] == "danger"
    assert site.get("/assets/check.js").status_code == 200
    for path in ("/index.html", "/api/dashboard", "/api/conversations", "/api/docs", "/docs", "/openapi.json"):
        assert site.get(path).status_code == 404


def test_the_public_site_says_when_the_page_is_not_built(tmp_path):
    with pytest.raises(FileNotFoundError, match="npm run build"):
        public.create_public_app(tmp_path)
