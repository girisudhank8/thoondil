from fastapi.testclient import TestClient

from thoondil_conversation.cli import build_dev, build_parser


def test_dev_wiring_end_to_end():
    app, runner, _ = build_dev(seed=True)
    client = TestClient(app)
    runner.run_once()  # drafts a reply to the seeded demo message
    [draft] = client.get("/api/drafts/pending").json()
    assert draft["model"] == "stub" and draft["conversation_id"] == "conv_demo_1"

    resp = client.post(f"/api/drafts/{draft['draft_id']}/decision",
                       json={"action": "approve", "officer_id": "OFC-1"})
    assert resp.status_code == 202
    runner.run_once()
    items = client.get("/api/conversations/conv_demo_1/transcript").json()
    assert [i["kind"] for i in items] == ["suspect", "ai"]
    assert items[1]["approved_by"] == "OFC-1" and items[1]["text"] == draft["text"]


def test_dev_paused_engagement_gets_no_draft():
    app, runner, _ = build_dev(seed=False)
    client = TestClient(app)
    client.post("/api/engagements/eng_demo/control", json={"command": "pause", "officer_id": "OFC-1"})
    client.post("/api/simulate/inbound",
                json={"conversation_id": "conv_x", "engagement_id": "eng_demo", "text": "hello?"})
    runner.run_once()
    assert client.get("/api/drafts/pending").json() == []


def test_parser_commands():
    parser = build_parser()
    assert parser.parse_args(["dev"]).port == 8765
    args = parser.parse_args(["seed-engagement", "--id", "eng_x", "--case-ref", "C/1", "--state", "active"])
    assert (args.id, args.case_ref, args.state) == ("eng_x", "C/1", "active")
    assert parser.parse_args(["set-state", "eng_x", "paused"]).state == "paused"
