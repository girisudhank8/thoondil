import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.schemas import EngagementState
from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.main import create_app

from factories import T0


@pytest.fixture
def r():
    return fakeredis.FakeRedis(server=fakeredis.FakeServer(), decode_responses=True)


@pytest.fixture
def repo():
    return InMemoryEngagementRepo(
        [EngagementRow("eng_1", "TNCCPS/2026/0001", EngagementState.ACTIVE, target="t1", platform="simulator")]
    )


@pytest.fixture
def client(r, repo):
    app = create_app(r, repo, meta={"mode": "test", "drafter": "stub"}, clock=lambda: T0)
    return TestClient(app)
