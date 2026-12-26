from app.modules.profiling.correlate import Index
from app.modules.profiling.extract import extract


def norms(text):
    return [(f.type, f.value_norm) for f in extract(text)]


def test_upi_normalised_and_span_exact():
    text = "Pay QuickDeals@OKAXIS."
    [f] = extract(text)
    assert f.value_norm == "quickdeals@okaxis"
    assert text[slice(*f.span)] == f.value == "QuickDeals@OKAXIS"


def test_email_is_not_upi():
    assert norms("mail me a.b@gmail.com") == [("email", "a.b@gmail.com")]


def test_phone_formats_match():
    for t in ("9876543210", "+91 98765 43210", "098765-43210", "no.9876543210"):
        assert norms(t) == [("phone", "+919876543210")], t


def test_long_numbers_and_upi_digits_are_not_phones():
    assert norms("order 123498765432101") == []
    assert norms("9876543210@ybl") == [("upi_id", "9876543210@ybl")]


def test_urls():
    assert norms("see WWW.Shop.in/A, or bit.ly/x1.") == [
        ("url", "http://www.shop.in/A"), ("url", "http://bit.ly/x1")]


def test_match_needs_two_conversations_and_is_stable():
    i = Index()
    assert i.add("a", "upi_id", "x@ybl", False) == []
    assert i.add("a", "upi_id", "x@ybl", False) == []
    [h] = i.add("b", "upi_id", "x@ybl", False)
    assert i.add("b", "upi_id", "x@ybl", False) == [h]
    assert i.add("a", "upi_id", "x@ybl", False)[0].hit_id == h.hit_id


def test_simulated_never_matches_real():
    i = Index()
    i.add("a", "upi_id", "x@ybl", True)
    assert i.add("b", "upi_id", "x@ybl", False) == []


def test_disguised_values_are_marked_inference():
    for text, norm in (("send to ravi.k at okaxis", "ravi.k@okaxis"),
                       ("call 9 8 7 6 5 4 3 2 1 0", "+919876543210")):
        [f] = extract(text)
        assert (f.value_norm, f.cls) == (norm, "inference")
    assert extract("meet me at home") == []


def test_saved_strength_profile_and_common_links(tmp_path):
    db = str(tmp_path / "p.db")
    Index(db).add("a", "upi_id", "x@ybl", False)
    i = Index(db)
    assert i.add("b", "upi_id", "x@ybl", False)[0].strength == "strong"
    assert i.profile("a") == {"upi_id": ["x@ybl"]}
    i.add("a", "url", "http://youtube.com/v", False)
    assert i.add("b", "url", "http://youtube.com/v", False) == []


def test_readme_demo_message():
    text = "Pay 500 to quickdeals@okaxis, WhatsApp wa.me/919876543210."
    assert norms(text) == [("upi_id", "quickdeals@okaxis"),
                           ("url", "http://wa.me/919876543210"),
                           ("phone", "+919876543210")]


def test_bank_account_and_ifsc():
    assert norms("A/c no: 123456789012 IFSC sbin0001234") == [
        ("bank_account", "123456789012"), ("ifsc", "SBIN0001234")]
    assert Index().add("a", "ifsc", "SBIN0001234", False) == []
    i = Index()
    i.add("a", "ifsc", "SBIN0001234", False)
    assert i.add("b", "ifsc", "SBIN0001234", False) == []


def test_bank_account_in_groups_or_named_after_the_number():
    account = [("bank_account", "123456789012")]
    assert norms("acc no: 1234 5678 9012") == norms("a/c 1234-5678-9012 today") == account
    assert norms("123456789012 is my account number") == norms("123456789012 is the bank a/c") == account
    # the account must not swallow the phone number after it
    for number in ("123456789012", "1234 5678 9012"):
        assert norms(f"account {number} 9876543210") == [*account, ("phone", "+919876543210")]


def test_phone_near_the_word_account_stays_a_phone():
    phone = [("phone", "+919876543210")]
    for text in ("account 98765 43210", "9876543210 is my WhatsApp account", "9876543210 is the account manager",
                 "call 9876543210 account details will come"):
        assert norms(text) == phone, text
