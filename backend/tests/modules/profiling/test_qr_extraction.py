"""Module 3 on QR codes: the payment ID inside a code counts like one in the text."""

import pytest

from app.modules.profiling.correlate import Index
from app.modules.profiling.extract import extract_qr
from app.modules.profiling.service import ProfilingService
from app.schemas import CorrelationHit, IndicatorsExtracted, decode, encode, topics
from factories import make_msg, make_photo

QR = "upi://pay?pa=QuickDeals@okaxis&pn=Quick%20Deals&am=500"


def found(payload):
    return {(f.type, f.value_norm, f.cls) for f in extract_qr(payload) if f.type != "qr_payload"}


def test_a_upi_code_gives_the_payee_and_the_name_it_claims():
    assert found(QR) == {("upi_id", "quickdeals@okaxis", "observed"), ("person_name", "quick deals", "claim")}
    assert extract_qr(QR)[0][:3] == ("qr_payload", QR, QR)


@pytest.mark.parametrize("payload", [
    "UPI://PAY?PA=quickdeals@okaxis", "upi://mandate?pa=quickdeals@okaxis&am=1", "upi:pay?pa=quickdeals%40okaxis"])
def test_other_ways_to_write_a_upi_code(payload):
    assert ("upi_id", "quickdeals@okaxis", "observed") in found(payload)


def test_a_code_that_pays_a_bank_account():
    assert found("upi://pay?pa=123456789012@SBIN0001234.ifsc.npci") == {
        ("bank_account", "123456789012", "observed"), ("ifsc", "SBIN0001234", "observed")}


def test_a_web_link_in_a_code():
    assert found("https://Fast-Loan.example/apply") == {("url", "https://fast-loan.example/apply", "observed")}


@pytest.mark.parametrize("payload", ["upi://pay", "upi://pay?pa=", "upi://pay?pa=<script>", "WIFI:S:home;;", "upi://[bad"])
def test_codes_without_a_usable_id_only_keep_the_text(payload):
    assert found(payload) == set()


def test_only_a_payment_code_counts_as_payment_details():
    """Module 2 stops asking where the money goes once it has a payment detail."""
    assert [f.type for f in extract_qr("https://fast-loan.example")] == ["url"]
    assert extract_qr("WIFI:S:home;;") == []


def handle(r, service, *messages):
    for m in messages:
        service.handle(topics.MSG_INBOUND, {k: v for k, v in encode(m).items()})
    return ([decode(f, IndicatorsExtracted) for _, f in r.xrange(topics.INDICATORS_EXTRACTED)],
            [decode(f, CorrelationHit) for _, f in r.xrange(topics.CORRELATION_HIT)])


def test_a_code_in_one_chat_matches_the_same_id_typed_in_another(r):
    photo = make_photo(QR)
    events, hits = handle(r, ProfilingService(r, Index()), make_msg("m1", "", attachments=[photo]),
                          make_msg("m2", "pay quickdeals@okaxis", conversation_id="conv_2"))
    upi = next(i for i in events[0].indicators if i.type == "upi_id")
    assert (upi.detector, upi.span, upi.source_sha256) == ("qr.upi_id", None, photo.sha256)
    assert [h.shared[0].value for h in hits] == ["quickdeals@okaxis"]


def test_the_same_code_in_two_chats_is_one_match_and_a_shared_name_is_none(r):
    _, hits = handle(r, ProfilingService(r, Index()), make_msg("m1", "", attachments=[make_photo(QR)]),
                     make_msg("m2", "", conversation_id="conv_2", attachments=[make_photo(QR)]))
    assert [h.shared[0].type for h in hits] == ["upi_id"]


def test_a_repeated_code_or_message_gives_each_detail_one_id(r):
    msg = make_msg("m1", "", attachments=[make_photo(QR), make_photo(QR, data=b"again")])
    events, _ = handle(r, ProfilingService(r, Index()), msg, msg)
    ids = [[i.indicator_id for i in e.indicators] for e in events]
    assert ids[0] == ids[1] and len(set(ids[0])) == len(ids[0]) == 3


EMV = "00020101021126330010A0000005240115Merchant@okaxis5204541153033565802IN5908Merchant6007Chennai63041A2B"


def test_a_shop_code_gives_the_payee_inside_it():
    """BharatQR packs its fields together, so reading it as text gave one long, false UPI ID."""
    assert found(EMV) == {("upi_id", "merchant@okaxis", "observed"), ("person_name", "merchant", "claim")}
    assert extract_qr(EMV)[0][:3] == ("qr_payload", EMV, EMV)


@pytest.mark.parametrize("payload", ["000201", "0002012699", "000201xx", EMV[:40], "00020126220010A0000005240104abcd"])
def test_a_broken_shop_code_gives_no_id(payload):
    assert found(payload) == set()
