"""/api/dashboard/roles"""

from app.schemas import topics
from factories import make_msg, xadd


def test_roles_need_a_signed_in_officer(client, r, monkeypatch):
    monkeypatch.setenv("DASHBOARD_ACCESS_CODE", "code")
    xadd(r, topics.MSG_INBOUND, make_msg(text="Part time job iruku"))
    assert client.get("/api/dashboard/roles").status_code == 401
    client.post("/api/dashboard/session", json={"officer_id": "OFC-1", "access_code": "code"})
    [gang] = client.get("/api/dashboard/roles").json()
    assert gang["accounts"][0]["evidence"]["recruits"][0]["quote"] == "Part time job iruku"
