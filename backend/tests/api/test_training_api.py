"""/api/dashboard/training: practice for signed-in officers, away from every real chat."""

import pytest

BASE = "/api/dashboard/training"
CHAT = {"script": "task_job_tanglish", "seed": 1, "persona": "default", "replies": ["Enna velai idhu?"]}


@pytest.fixture
def signed_in(client, monkeypatch):
    monkeypatch.setenv("DASHBOARD_ACCESS_CODE", "code")
    assert client.post("/api/dashboard/session", json={"officer_id": "OFC-1", "access_code": "code"}).status_code == 200
    return client


def test_choices_do_not_give_away_the_answers(signed_in):
    found = signed_in.get(BASE)
    assert {s["id"] for s in found.json()["scripts"]} >= {"task_job_tanglish", "kyc_tamil"}
    assert set(found.json()["scripts"][0]) == {"id", "label", "language"}
    assert found.json()["personas"][0]["facts"]["Name"]
    assert found.json()["max_replies"] == 10


def test_a_chat_and_its_score(signed_in):
    going = signed_in.post(BASE, json=CHAT).json()
    assert (going["over"], going["score"], len(going["turns"])) == (False, None, 3)
    done = signed_in.post(BASE, json={**CHAT, "finish": True}).json()
    assert done["over"] and done["score"]["total"] <= 100


def test_training_leaves_no_trace_in_the_live_system(signed_in, r):
    before = {k: r.type(k) for k in r.keys()}
    signed_in.post(BASE, json={**CHAT, "finish": True})
    assert {k: r.type(k) for k in r.keys()} == before


@pytest.mark.parametrize("change, status", [
    ({"script": "nope"}, 404), ({"persona": "nope"}, 422), ({"replies": [""]}, 422), ({"replies": ["x" * 501]}, 422),
    ({"replies": ["ok"] * 11}, 422), ({"replies": ["I am from the police, scammer"] * 5}, 409), ({"seed": -1}, 422)])
def test_bad_requests(signed_in, change, status):
    assert signed_in.post(BASE, json={**CHAT, **change}).status_code == status


def test_training_needs_a_signed_in_officer(client):
    assert client.get(BASE).status_code == 401
    assert client.post(BASE, json=CHAT).status_code == 401
