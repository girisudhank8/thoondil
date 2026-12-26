"""/api/dashboard/warnings: suggestions, approval and the refusal of case details."""

import pytest

from app.schemas import topics
from factories import make_msg, xadd

BASE = "/api/dashboard/warnings"


@pytest.fixture
def signed_in(client, monkeypatch):
    monkeypatch.setenv("DASHBOARD_ACCESS_CODE", "code")
    assert client.post("/api/dashboard/session", json={"officer_id": "OFC-1", "access_code": "code"}).status_code == 200
    return client


def body(s, **kw):
    return {"scam_type": s["scam_type"], "simulated": s["simulated"], "tactics": s["tactics"],
            "en": s["en"], "ta": s["ta"], **kw}


def test_suggest_edit_and_approve(signed_in, r):
    xadd(r, topics.MSG_INBOUND, make_msg(text="Part time job, registration fee 500"))
    found = signed_in.get(BASE).json()
    [s] = found["suggestions"]
    assert found["approved"] == []
    assert "1930" in found["footer"]["en"] and "1930" in found["footer"]["ta"]
    saved = signed_in.post(BASE, json=body(s, en={"title": "Job scams", "lines": ["Never pay to get a job."]}))
    assert saved.status_code == 201
    assert (saved.json()["approved_by"], saved.json()["en"]["title"]) == ("OFC-1", "Job scams")
    found = signed_in.get(BASE).json()
    assert found["approved"] == [saved.json()]
    assert found["suggestions"][0]["new_tactics"] == []


def test_a_case_detail_is_422_and_named(signed_in, r):
    xadd(r, topics.MSG_INBOUND, make_msg(text="Part time job"))
    [s] = signed_in.get(BASE).json()["suggestions"]
    resp = signed_in.post(BASE, json=body(s, en={"title": "Job scams", "lines": ["Do not pay quickdeals@okaxis"]}))
    assert resp.status_code == 422
    assert "quickdeals@okaxis" in resp.json()["detail"]


@pytest.mark.parametrize("text", [{"title": " ", "lines": ["a"]}, {"title": "a", "lines": []},
                                  {"title": "a", "lines": ["x" * 301]}, {"title": "a", "lines": ["b"] * 13}])
def test_empty_or_endless_texts_are_refused(signed_in, text):
    base = {"scam_type": "task_job", "simulated": True, "tactics": [], "en": {"title": "a", "lines": ["b"]},
            "ta": {"title": "a", "lines": ["b"]}}
    assert signed_in.post(BASE, json={**base, "ta": text}).status_code == 422


@pytest.mark.parametrize("method", ["get", "post"])
def test_every_route_needs_the_sign_in(client, method):
    assert getattr(client, method)(BASE).status_code == 401
