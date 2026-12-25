def test_list_personas(client):
    resp = client.get("/api/personas")
    assert resp.status_code == 200
    ids = [p["id"] for p in resp.json()]
    assert ids[0] == "default" and set(ids) == {"default", "student", "homemaker", "retiree", "shopkeeper"}
    assert all(p["label"] and p["sketch"] and p["facts"]["Name"] for p in resp.json())


def test_engagement_shows_default_persona(client):
    [eng] = client.get("/api/engagements").json()
    assert eng["persona"] == "default"


def test_set_persona(client):
    resp = client.put("/api/engagements/eng_1/persona", json={"persona": "homemaker", "officer_id": "OFC-1"})
    assert resp.status_code == 200 and resp.json()["persona"] == "homemaker"
    [eng] = client.get("/api/engagements").json()
    assert eng["persona"] == "homemaker"


def test_set_persona_rejects_unknown_persona(client):
    resp = client.put("/api/engagements/eng_1/persona", json={"persona": "pirate", "officer_id": "OFC-1"})
    assert resp.status_code == 422
    assert client.get("/api/engagements").json()[0]["persona"] == "default"


def test_set_persona_unknown_engagement(client):
    resp = client.put("/api/engagements/eng_x/persona", json={"persona": "student", "officer_id": "OFC-1"})
    assert resp.status_code == 404


def test_set_persona_needs_officer(client):
    resp = client.put("/api/engagements/eng_1/persona", json={"persona": "student", "officer_id": "  "})
    assert resp.status_code == 422
