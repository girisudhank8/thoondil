"""The browser opens nothing that an officer has not approved."""

import pytest

from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.browser_agent.__main__ import approved_engagement
from app.schemas import EngagementState


def repo(state=EngagementState.ACTIVE, target="http://127.0.0.1:8770", platform="website"):
    return InMemoryEngagementRepo([EngagementRow("eng_1", "C/1", state, target, platform)])


def test_an_active_website_engagement_is_opened():
    assert approved_engagement(repo(), "eng_1").target == "http://127.0.0.1:8770"


@pytest.mark.parametrize("bad", [
    repo(state=EngagementState.PENDING_APPROVAL), repo(state=EngagementState.TERMINATED),
    repo(platform="telegram"), repo(target="file:///C:/"), repo(target=None),
    InMemoryEngagementRepo(),
])
def test_anything_else_is_refused(bad):
    with pytest.raises(SystemExit):
        approved_engagement(bad, "eng_1")
