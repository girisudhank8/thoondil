import re

import pytest

from thoondil_contracts.ids import new_id


def test_new_id_format_and_uniqueness():
    ids = {new_id("drf") for _ in range(1000)}
    assert len(ids) == 1000
    assert all(re.fullmatch(r"drf_[0-9A-HJKMNP-TV-Z]{26}", i) for i in ids)
    with pytest.raises(ValueError):
        new_id("Bad-Prefix")
