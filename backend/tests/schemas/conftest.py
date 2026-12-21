import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def nm_dict() -> dict:
    return load_fixture("normalized_message_v1.json")


@pytest.fixture
def load_json():
    return load_fixture
