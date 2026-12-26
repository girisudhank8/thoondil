"""Evidence packs: a conversation's records in a ZIP that shows any later change."""

import base64
import io
import json
import zipfile
from datetime import timedelta

import pytest

from app.modules.agent.evidence import check_pack, issued_packs, make_pack
from app.schemas import (
    CaseControl, CorrelationHit, DeliveryReceipt, MatchDecision, NormalizedMessage, encode, sha256_hex, topics,
)
from factories import T0, make_decision, make_draft, make_indicators, make_msg, make_outbound, make_photo, xadd

RAW = '{"message": {"text": "Pay 500 to quickdeals@okaxis"}}'


def seed(r, **msg):
    r.hset("raw:telegram", "msg_1", RAW)
    xadd(r, topics.MSG_INBOUND, make_msg(**{**dict(
        text="Pay 500 to quickdeals@okaxis", raw_ref="redis:raw:telegram:msg_1", raw_sha256=sha256_hex(RAW)), **msg}))
    xadd(r, topics.MSG_INBOUND, make_msg("msg_other", "Someone else's chat", conversation_id="conv_9"))
    xadd(r, topics.DRAFT_PENDING, make_draft(text="Seri sir, enna velai?"))
    xadd(r, topics.DRAFT_DECISION, make_decision(action="edit", edited_text="Enna velai sis?"))
    xadd(r, topics.MSG_OUTBOUND_REQUEST, make_outbound())
    xadd(r, topics.MSG_DELIVERY, DeliveryReceipt(request_id="req_1", status="sent", at=T0))
    xadd(r, topics.MSG_DELIVERY, DeliveryReceipt(request_id="req_other", status="sent", at=T0))
    event = make_indicators([("ind_1", "upi_id", "quickdeals@okaxis")])
    good = event.indicators[0].model_copy(update={"source_sha256": sha256_hex("Pay 500 to quickdeals@okaxis")})
    xadd(r, topics.INDICATORS_EXTRACTED, event.model_copy(update={"indicators": [good]}))
    xadd(r, topics.CORRELATION_HIT, CorrelationHit(
        hit_id="hit_1", case_ref="TNCCPS/2026/0001", a={"conversation_id": "conv_1", "account": "HR Priya"},
        b={"conversation_id": "conv_9", "account": "Quick Loans"}, strength="exact", meaning="same_payee",
        shared=[{"type": "upi_id", "value": "quickdeals@okaxis", "indicator_ids": ["ind_1"], "specificity": 0.9}],
        score=0.9, caveat="A lead, not proof of identity."))
    xadd(r, topics.MATCH_DECISION, MatchDecision(hit_id="hit_1", decision="approved", officer_id="OFC-2", decided_at=T0))
    xadd(r, topics.CASE_CONTROL, CaseControl(command_id="cmd_1", case_ref="TNCCPS/2026/0001", engagement_id="eng_1",
                                             command="pause", issued_by="OFC-3", issued_at=T0))


def pack(r, conversation_id="conv_1"):
    return make_pack(r, conversation_id, officer_id="OFC-1", at=T0 + timedelta(hours=1))


def names(data):
    return zipfile.ZipFile(io.BytesIO(data)).namelist()


def read(data, name):
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode()


def rewrite(data, change):
    """The same ZIP after ``change(files)``, as someone tampering with it would save it."""
    files = {n: zipfile.ZipFile(io.BytesIO(data)).read(n) for n in names(data)}
    change(files)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return out.getvalue()


def test_pack_holds_every_record_of_the_conversation_and_no_other(r):
    seed(r)
    records = [json.loads(line) for line in read(pack(r).data, "records.jsonl").splitlines()]
    assert [x["seq"] for x in records] == list(range(1, 10))
    assert {x["stream"] for x in records} == {
        topics.MSG_INBOUND, topics.DRAFT_PENDING, topics.DRAFT_DECISION, topics.MSG_OUTBOUND_REQUEST,
        topics.MSG_DELIVERY, topics.INDICATORS_EXTRACTED, topics.CORRELATION_HIT, topics.MATCH_DECISION,
        topics.CASE_CONTROL}
    assert "Someone else's chat" not in read(pack(r).data, "records.jsonl")
    assert "req_other" not in read(pack(r).data, "records.jsonl")


def test_records_are_copied_exactly_as_stored(r):
    seed(r)
    stored = r.xrange(topics.MSG_INBOUND)[0][1]["payload"]
    first = json.loads(read(pack(r).data, "records.jsonl").splitlines()[0])
    assert first["payload"] == stored
    assert first["sha256"] == sha256_hex(stored)


def test_unknown_conversation_has_no_pack(r):
    with pytest.raises(KeyError):
        pack(r, "conv_none")


def test_original_message_is_included_and_matches_the_hash_taken_on_receipt(r):
    seed(r)
    made = pack(r)
    assert read(made.data, "originals/msg_1.json") == RAW
    assert made.info.warnings == []


def test_warns_when_the_stored_original_no_longer_matches(r):
    seed(r)
    r.hset("raw:telegram", "msg_1", RAW.replace("500", "900"))
    [warning] = pack(r).info.warnings
    assert "msg_1" in warning and "received" in warning


def test_warns_when_the_original_is_missing(r):
    seed(r)
    r.delete("raw:telegram")
    [warning] = pack(r).info.warnings
    assert "msg_1" in warning


def test_warns_when_a_message_changed_after_its_details_were_extracted(r):
    seed(r)
    event = make_indicators([("ind_2", "phone", "9876543210")])  # hashed over another text
    xadd(r, topics.INDICATORS_EXTRACTED, event)
    [warning] = pack(r).info.warnings
    assert "msg_1" in warning and "text" in warning


def test_a_raw_ref_can_only_name_a_raw_store(r):
    r.set("dashboard:session:secret", "OFC-1")
    r.hset("lessons", "msg_1", "private")
    seed(r, raw_ref="redis:lessons:msg_1")
    made = pack(r)
    assert not [n for n in names(made.data) if n.startswith("originals/")]


def test_a_new_pack_is_intact_and_registered(r):
    seed(r)
    made = pack(r)
    result = check_pack(r, made.data)
    assert (result.status, result.problems) == ("intact", [])
    assert result.pack.pack_id == made.info.pack_id
    assert [p.pack_id for p in issued_packs(r)] == [made.info.pack_id]
    assert made.info.zip_sha256 == sha256_hex(made.data)


def test_changing_one_letter_of_a_record_is_found_and_named(r):
    seed(r)

    def change(files):
        files["records.jsonl"] = files["records.jsonl"].replace(b"quickdeals@okaxis", b"quickdealz@okaxis", 1)

    result = check_pack(r, rewrite(pack(r).data, change))
    assert result.status == "changed"
    assert any("Record 1" in p for p in result.problems)


@pytest.mark.parametrize("change, expected", [
    (lambda f: f.update({"report.html": f["report.html"] + b" "}), "report.html"),
    (lambda f: f.pop("originals/msg_1.json"), "originals/msg_1.json"),
    (lambda f: f.update({"extra.txt": b"x"}), "extra.txt"),
], ids=["report edited", "original removed", "file added"])
def test_changed_missing_and_added_files_are_named(r, change, expected):
    seed(r)
    result = check_pack(r, rewrite(pack(r).data, change))
    assert result.status == "changed"
    assert any(expected in p for p in result.problems)


def test_removing_a_record_breaks_the_chain(r):
    seed(r)

    def change(files):
        lines = files["records.jsonl"].splitlines(keepends=True)
        files["records.jsonl"] = b"".join(lines[:2] + lines[3:])

    result = check_pack(r, rewrite(pack(r).data, change))
    assert result.status == "changed"
    assert any("missing" in p or "Record 4" in p for p in result.problems)


def test_a_pack_rebuilt_with_fresh_hashes_is_not_the_one_issued(r, monkeypatch):
    """Someone who recomputes every hash inside the ZIP still cannot match our register."""
    seed(r)
    made = pack(r)

    def forge(files):
        files["report.html"] += b"<!-- forged -->"
        manifest = json.loads(files["manifest.json"])
        manifest["files"]["report.html"] = sha256_hex(files["report.html"])
        files["manifest.json"] = json.dumps(manifest).encode()

    result = check_pack(r, rewrite(made.data, forge))
    assert result.status == "changed"
    assert any("issued" in p for p in result.problems)


def test_a_consistent_pack_from_another_system_is_unknown(r):
    seed(r)
    made = pack(r)
    r.delete("evidence:packs")
    assert check_pack(r, made.data).status == "unknown"


@pytest.mark.parametrize("data", [b"", b"not a zip", b"PK\x03\x04broken"])
def test_files_that_are_not_packs_are_refused(r, data):
    with pytest.raises(ValueError):
        check_pack(r, data)


def test_a_zip_bomb_is_refused_before_it_is_unpacked(r):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", b"0" * 151_000_000)
    with pytest.raises(ValueError, match="large"):
        check_pack(r, out.getvalue())


@pytest.mark.parametrize("manifest", [b"[]", b"{}", b'{"files": 3}', b"\xff\xfe", b'{"files": {"a": 1}, "pack_id": []}'])
def test_a_broken_manifest_is_refused(r, manifest):
    seed(r)
    with pytest.raises(ValueError):
        check_pack(r, rewrite(pack(r).data, lambda f: f.update({"manifest.json": manifest})))


@pytest.mark.parametrize("records", [b"nonsense\n", b"[]\n", b'{"seq": 1}\n', b"\xff\n"])
def test_unreadable_records_are_a_finding_not_a_crash(r, records):
    seed(r)
    result = check_pack(r, rewrite(pack(r).data, lambda f: f.update({"records.jsonl": records})))
    assert result.status == "changed"


def test_report_shows_the_chat_the_approvals_and_the_match(r):
    seed(r)
    report = read(pack(r).data, "report.html")
    for text in ("Pay 500 to quickdeals@okaxis", "Enna velai sis?", "Seri sir, enna velai?", "OFC-1", "Quick Loans",
                 "OFC-2", "A lead, not proof of identity.", "OFC-3", "SIMULATED", "TNCCPS/2026/0001"):
        assert text in report, text


def test_report_says_exactly_what_was_compared(r):
    seed(r)
    assert "1 of 1 messages has a stored original that matched" in read(pack(r).data, "report.html")
    assert "text of 1 message" in read(pack(r).data, "report.html")


def test_report_does_not_claim_a_match_when_no_original_was_stored(r):
    xadd(r, topics.MSG_INBOUND, make_msg())
    report = read(pack(r).data, "report.html")
    assert "No original is stored for this conversation" in report
    assert "matched" not in report


def test_report_uses_plain_names_for_details(r):
    seed(r)
    report = read(pack(r).data, "report.html")
    assert "UPI ID" in report and "upi_id" not in report


def test_a_damaged_file_is_reported_once(r):
    seed(r)
    data = bytearray(pack(r).data)
    data[len(data) // 20] ^= 1  # inside records.jsonl, the first file
    result = check_pack(r, bytes(data))
    assert (result.status, len(result.problems)) == ("changed", 1)
    assert "records.jsonl" in result.problems[0]


def test_suspect_text_cannot_run_in_the_report(r):
    seed(r, text="<script>alert(1)</script><img src=x onerror=alert(1)>",
         sender={"platform_user_id": "1", "display_name": "<b>HR</b>"})
    made = pack(r)
    for name in ("report.html", "certificate-details.html"):
        page = read(made.data, name)
        assert "<script>" not in page and "<img" not in page and "<b>HR" not in page
        assert "default-src 'none'" in page


def test_a_message_delivered_twice_is_shown_once_but_both_records_are_kept(r):
    seed(r)
    r.xadd(topics.MSG_INBOUND, r.xrange(topics.MSG_INBOUND)[0][1])
    made = pack(r)
    assert made.info.record_count == 10
    assert read(made.data, "report.html").count("Pay 500 to quickdeals@okaxis") == 1


def test_certificate_details_give_the_hashes_and_leave_the_statements_to_a_person(r):
    seed(r)
    made = pack(r)
    page = read(made.data, "certificate-details.html")
    assert sha256_hex(read(made.data, "records.jsonl")) in page
    assert sha256_hex(RAW) in page
    assert "SHA-256" in page and "63(4)" in page
    assert "Part A" in page and "Part B" in page


@pytest.mark.parametrize("fields", [{"payload": "{broken"}, {"other": "x"}])
def test_an_undecodable_entry_is_skipped(r, fields):
    seed(r)
    r.xadd(topics.MSG_INBOUND, fields)
    assert pack(r).info.record_count == 9


def test_odd_ids_make_safe_file_names(r):
    seed(r, message_id="../../evil", raw_ref="redis:raw:telegram:../../evil")
    r.hset("raw:telegram", "../../evil", RAW)
    made = pack(r)
    [name] = [n for n in names(made.data) if n.startswith("originals/")]
    assert ".." not in name and name.count("/") == 1
    assert check_pack(r, made.data).status == "intact"


def test_pictures_are_in_the_pack_and_checked(r):
    photo = make_photo("upi://pay?pa=quickdeals@okaxis")
    seed(r, attachments=[photo])
    r.hset("raw:telegram:files", photo.sha256, base64.b64encode(b"picture").decode())
    made = pack(r)
    name = f"originals/{photo.sha256}.jpg"
    assert zipfile.ZipFile(io.BytesIO(made.data)).read(name) == b"picture"
    assert made.info.warnings == []
    report = read(made.data, "report.html")
    assert "Photo with a QR code: upi://pay?pa=quickdeals@okaxis" in report and name in report

    r.hset("raw:telegram:files", photo.sha256, base64.b64encode(b"another").decode())
    [warning] = pack(r).info.warnings
    assert "picture" in warning
    r.hset("raw:telegram:files", photo.sha256, "not base64!")
    assert len(pack(r).info.warnings) == 1
    r.delete("raw:telegram:files")
    assert len(pack(r).info.warnings) == 1


@pytest.mark.parametrize("payload, warned", [
    (lambda p: p[:-5], True),  # nobody can tell whose record this was
    (lambda p: p.replace('"message_id"', '"x"'), True),
    (lambda p: p.replace('"message_id"', '"x"').replace("conv_1", "conv_9"), False)])  # clearly another chat's
def test_a_record_that_cannot_be_read_is_reported(r, payload, warned):
    seed(r)
    fields = encode(make_msg("msg_2", "Pay to bad@okaxis"))
    r.xadd(topics.MSG_INBOUND, {**fields, "payload": payload(fields["payload"])})
    warnings = pack(r).info.warnings
    assert any("cannot be read" in w for w in warnings) == warned
    assert ("cannot be read" in read(pack(r).data, "report.html")) == warned


def test_a_file_that_was_never_received_is_reported(r):
    seed(r)
    xadd(r, topics.MSG_INBOUND, make_msg("msg_2", "Pay here", not_kept=["photo"]))
    made = pack(r)
    assert any("photo" in w and "msg_2" in w for w in made.info.warnings)
    assert "Photo that could not be saved" in read(made.data, "report.html")


def test_a_pack_that_could_not_be_checked_is_never_made(r, monkeypatch):
    seed(r)
    monkeypatch.setattr("app.modules.agent.evidence.MAX_UNPACKED", 1000)
    with pytest.raises(ValueError, match="too large"):
        pack(r)
    assert issued_packs(r) == []
