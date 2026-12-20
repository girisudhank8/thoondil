import pytest

from thoondil_contracts import EngagementState as S, InvalidTransition


def test_in_memory_repo_set_state_validates(repo):
    assert repo.get_state("eng_1") is S.ACTIVE
    assert repo.set_state("eng_1", S.PAUSED).state is S.PAUSED
    assert repo.get_state("eng_1") is S.PAUSED
    repo.set_state("eng_1", S.TERMINATED)
    with pytest.raises(InvalidTransition):
        repo.set_state("eng_1", S.ACTIVE)
    with pytest.raises(KeyError):
        repo.set_state("eng_missing", S.ACTIVE)
    assert repo.get_state("eng_missing") is None


def test_in_memory_repo_upsert_and_list(repo):
    from thoondil_conversation.engagements import EngagementRow

    repo.upsert(EngagementRow("eng_2", "CASE/2", S.DRAFT))
    assert [row.id for row in repo.list_all()] == ["eng_1", "eng_2"]
    assert repo.get("eng_2").case_ref == "CASE/2"
