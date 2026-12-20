import pytest

from thoondil_contracts.content_rules import check_outbound_text


def test_content_allows_plain_tanglish():
    c = check_outbound_text("Sari sis, eppadi pay pannanum?")
    assert c.verdict == "send" and c.reasons == ()


def test_content_allows_numbers_and_ellipsis():
    assert check_outbound_text("ok... 150 rs, 3.5 hours?").verdict == "send"


def test_content_allows_tamil_script():
    assert check_outbound_text("சரி, எப்படி பணம் கட்டணும்?").verdict == "send"


@pytest.mark.parametrize(
    "text",
    [
        "check https://x.com/a",
        "go to www.abc.in now",
        "msg me wa.me/919800000000",
        "join t.me/joinchat",
        "pay at quickdeals.test/pay",
    ],
)
def test_content_blocks_links(text):
    c = check_outbound_text(text)
    assert c.verdict == "block" and "contains_link" in c.reasons


def test_content_blocks_empty_and_too_long():
    assert check_outbound_text("   ").reasons == ("empty",)
    c = check_outbound_text("a" * 11, max_chars=10)
    assert c.verdict == "block" and c.reasons == ("too_long",)
