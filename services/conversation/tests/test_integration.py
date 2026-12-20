"""Needs the docker compose services (postgres): run on an LLM/Docker-capable laptop with
    docker compose up -d && pytest -m integration
"""

import os

import pytest
from langgraph.checkpoint.postgres import PostgresSaver

from thoondil_contracts import EngagementState as S
from thoondil_conversation.engagements import EngagementRow, PostgresEngagementRepo
from thoondil_conversation.graph import AgentDeps, build_graph, handle_decision, handle_inbound
from thoondil_conversation.ports import RecordingPublisher
from thoondil_conversation.drafter import StubDrafter

from factories import make_decision, make_msg

pytestmark = pytest.mark.integration

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://thoondil:change-me@localhost:5432/thoondil")


def test_postgres_engagement_repo_roundtrip():
    repo = PostgresEngagementRepo(DATABASE_URL)
    repo.upsert(EngagementRow("eng_it_1", "CASE/IT/1", S.ACTIVE, target="t", platform="simulator"))
    assert repo.get_state("eng_it_1") is S.ACTIVE
    assert repo.set_state("eng_it_1", S.PAUSED).state is S.PAUSED
    assert repo.get("eng_it_1").state is S.PAUSED
    assert "eng_it_1" in [row.id for row in repo.list_all()]


def test_postgres_checkpointer_survives_restart():
    repo = PostgresEngagementRepo(DATABASE_URL)
    repo.upsert(EngagementRow("eng_it_2", "CASE/IT/2", S.ACTIVE))
    pub = RecordingPublisher()
    deps = AgentDeps(drafter=StubDrafter(), engagements=repo, publisher=pub)
    conv = f"conv_it_{os.getpid()}"
    with PostgresSaver.from_conn_string(DATABASE_URL) as saver:
        saver.setup()
        graph = build_graph(deps, saver)
        msg = make_msg("msg_it_1", "hi", conversation_id=conv, engagement_id="eng_it_2", case_ref="CASE/IT/2")
        assert handle_inbound(graph, msg) == "awaiting_approval"
    draft = pub.sent[0][1]
    with PostgresSaver.from_conn_string(DATABASE_URL) as saver:  # a fresh process would do the same
        graph = build_graph(deps, saver)
        assert handle_decision(graph, make_decision(draft.draft_id, conv)) == "sent"
