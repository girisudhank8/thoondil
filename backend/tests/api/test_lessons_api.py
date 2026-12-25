from app.modules.agent.stores import RedisLessonStore

from factories import make_lesson as lesson


def add(r, **kw):
    RedisLessonStore(r).record(lesson(status="proposed", **kw))


def test_lessons_are_listed(client, r):
    assert client.get("/api/lessons").json() == []
    add(r)
    [got] = client.get("/api/lessons").json()
    assert got["lesson_id"] == "les_1" and got["status"] == "proposed" and got["test"] is None


def test_a_lesson_is_tested_then_switched_on_and_off(client, r):
    add(r, better="Bro vera number irukka?")
    on = {"status": "active", "officer_id": "OFC-2"}
    refused = client.post("/api/lessons/les_1/status", json=on)
    assert refused.status_code == 409 and "simulator" in refused.json()["detail"]
    tested = client.post("/api/lessons/les_1/test").json()
    assert tested["test"]["used"] > 0 and tested["status"] == "proposed"
    assert client.post("/api/lessons/les_1/status", json=on).json()["status"] == "active"
    off = client.post("/api/lessons/les_1/status", json={**on, "status": "off"}).json()
    assert off["status"] == "off" and off["status_by"] == "OFC-2"


def test_unknown_lesson_and_missing_officer(client, r):
    assert client.post("/api/lessons/nope/test").status_code == 404
    assert client.post("/api/lessons/nope/status", json={"status": "off", "officer_id": "O"}).status_code == 404
    add(r)
    assert client.post("/api/lessons/les_1/status", json={"status": "off", "officer_id": " "}).status_code == 422
    assert client.post("/api/lessons/les_1/status", json={"status": "proposed", "officer_id": "O"}).status_code == 422


def test_practice_chat(client, r):
    scripts = client.get("/api/practice/scripts").json()
    assert {"id", "label", "language"} == set(scripts[0]) and len(scripts) == 6
    keys = set(r.keys())
    got = client.post("/api/practice", json={"script": "parcel_english", "seed": 1, "persona": "retiree"}).json()
    assert got["score"]["total"] > 0 and got["turns"][0]["role"] == "suspect" and got["persona"] == "retiree"
    assert set(r.keys()) == keys  # nothing reached the live streams


def test_practice_rejects_unknown_choices(client):
    assert client.post("/api/practice", json={"script": "nope"}).status_code == 404
    assert client.post("/api/practice", json={"script": "parcel_english", "persona": "pirate"}).status_code == 422
