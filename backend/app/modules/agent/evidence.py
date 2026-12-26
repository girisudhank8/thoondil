"""Evidence packs: everything the system holds about one conversation, in a ZIP that
shows whether anything in it was changed later.

* ``report.html``: the chat, approvals, details found, matches and officer commands, to print.
* ``records.jsonl``: the stream entries exactly as stored. Each line has the SHA-256 of its
  record and a chain value over all lines so far, so an edited, removed or moved record shows.
* ``originals/``: the platform messages as received.
* ``certificate-details.html``: facts to copy into the certificate under section 63(4) of the
  Bharatiya Sakshya Adhiniyam, 2023. It makes no statement on anybody's behalf.
* ``manifest.json``: the SHA-256 of every other file.

The hash of the manifest is kept in Redis (``evidence:packs``), because someone who edits a
pack can also recompute the hashes inside it. A pack shows changes made after it was created.
It cannot show that nobody changed Redis before that, beyond the hashes compared in ``_warnings``.
"""

from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from html import escape
from typing import Literal, NamedTuple

import redis
from pydantic import BaseModel, ValidationError

from app.modules.agent.views import entry_key, transcript
from app.schemas import (
    AUDIO_TYPES, GENESIS_HASH, PAYLOAD_FIELD, Attachment, CaseControl, ContractError, CorrelationHit, DeliveryReceipt, DraftDecision, DraftOutcome,
    DraftPending, IndicatorsExtracted, MatchDecision, NormalizedMessage, OutboundRequest, Sha256Hex, WireModel,
    chain_link, decode, new_id, sha256_hex, topics,
)

PACKS_KEY = "evidence:packs"  # pack_id -> PackInfo JSON
MAX_FILES = 5_000
MAX_UNPACKED = 150_000_000  # bytes; no pack is made that is too large to check
NOT_A_PACK = "This file is not a Thoondil evidence pack."
IST = timezone(timedelta(hours=5, minutes=30), "IST")

# In the order things happen, which settles ties between entries of the same millisecond.
STREAMS: tuple[tuple[str, type[WireModel]], ...] = (
    (topics.MSG_INBOUND, NormalizedMessage), (topics.INDICATORS_EXTRACTED, IndicatorsExtracted),
    (topics.CORRELATION_HIT, CorrelationHit), (topics.MATCH_DECISION, MatchDecision),
    (topics.DRAFT_PENDING, DraftPending), (topics.DRAFT_DECISION, DraftDecision),
    (topics.DRAFT_OUTCOME, DraftOutcome), (topics.MSG_OUTBOUND_REQUEST, OutboundRequest),
    (topics.MSG_DELIVERY, DeliveryReceipt), (topics.CASE_CONTROL, CaseControl),
)


class Record(BaseModel):
    """One line of ``records.jsonl``."""

    seq: int
    stream: str
    entry_id: str
    payload: str
    sha256: Sha256Hex
    chain: Sha256Hex


class PackFacts(BaseModel):
    pack_id: str
    conversation_id: str
    case_ref: str | None
    engagement_id: str | None
    account: str
    platform: str
    simulated: bool
    created_by: str
    created_at: datetime
    record_count: int
    chain_head: Sha256Hex
    warnings: list[str]  # what did not add up when the pack was made


class Manifest(PackFacts):
    files: dict[str, Sha256Hex]


class PackInfo(PackFacts):
    manifest_sha256: Sha256Hex
    zip_sha256: Sha256Hex


class Pack(NamedTuple):
    data: bytes
    info: PackInfo


class PackCheck(BaseModel):
    status: Literal["intact", "changed", "unknown"]  # unknown: consistent, but not in our register
    problems: list[str]
    pack: PackFacts


class _Entry(NamedTuple):
    stream: str
    entry_id: str
    payload: str
    model: WireModel


def _may_be_about(payload: str, conversation_id: str) -> bool:
    try:
        return json.loads(payload).get("conversation_id") in (None, conversation_id)
    except (ValueError, AttributeError):
        return True  # nobody can tell whose it is


def _collect(r: redis.Redis, conversation_id: str) -> tuple[list[_Entry], list[str]]:
    """Every entry about the conversation, oldest first, and a warning for each that cannot be read."""
    found: dict[str, list[_Entry]] = {}
    warnings = []
    for stream, model in STREAMS:
        found[stream] = []
        for entry_id, fields in r.xrange(stream):
            try:
                decoded = decode(fields, model)
            except ContractError:
                if _may_be_about(fields.get(PAYLOAD_FIELD, ""), conversation_id):
                    warnings.append(f"Record {entry_id} in {stream} cannot be read. It may belong to this chat, and it is not in the pack.")
                continue
            found[stream].append(_Entry(stream, entry_id, fields[PAYLOAD_FIELD], decoded))
    mine = [e for e in found[topics.MSG_INBOUND] if e.model.conversation_id == conversation_id]
    engagements = {e.model.engagement_id for e in mine} - {None}
    requests = {e.model.request_id for e in found[topics.MSG_OUTBOUND_REQUEST]
                if e.model.conversation_id == conversation_id}
    hits = {e.model.hit_id for e in found[topics.CORRELATION_HIT]
            if conversation_id in (e.model.a.conversation_id, e.model.b.conversation_id)}

    def about(entry: _Entry) -> bool:
        m = entry.model
        if isinstance(m, DeliveryReceipt):
            return m.request_id in requests
        if isinstance(m, (CorrelationHit, MatchDecision)):
            return m.hit_id in hits
        if isinstance(m, CaseControl):
            return m.engagement_id in engagements
        return m.conversation_id == conversation_id

    order = {stream: i for i, (stream, _) in enumerate(STREAMS)}
    entries = [e for group in found.values() for e in group if about(e)]
    return sorted(entries, key=lambda e: (entry_key(e.entry_id)[0], order[e.stream], entry_key(e.entry_id)[1])), warnings


def _stored(r: redis.Redis, ref: str | None, field: str) -> str | None:
    """What a connector kept under ``redis:raw:<store>:<field>``. Refs come with the message,
    so only stores named ``raw:`` are ever read."""
    if not ref or not ref.startswith("redis:raw:") or not ref.endswith(f":{field}"):
        return None
    return r.hget(ref.removeprefix("redis:").removesuffix(f":{field}"), field)


def kept_file(r: redis.Redis, att: Attachment) -> bytes:
    """The picture or recording as received, or nothing when it is no longer stored."""
    try:
        return base64.b64decode(_stored(r, att.ref, att.sha256) or "", validate=True)
    except ValueError:
        return b""


def _originals(r: redis.Redis, inbound: Sequence[NormalizedMessage]) -> tuple[dict[str, bytes], list[str]]:
    files: dict[str, bytes] = {}
    warnings = []
    for att in (a for m in inbound for a in m.attachments):
        picture = kept_file(r, att)
        if sha256_hex(picture) != att.sha256:
            kind = "recording" if att.type == "voice" else "picture"
            warnings.append(f"The {kind} {att.sha256[:12]} is no longer stored as it was received.")
        if picture:
            files[_picture_name(att)] = picture
    for msg in inbound:
        warnings += [f"The {'recording' if kind == 'voice' else 'photo'} in message {msg.message_id} could not be saved when it arrived."
                     for kind in msg.not_kept]
        if not (msg.raw_ref or "").startswith("redis:"):
            continue  # a web page saved by the browser agent; its hash is in the report
        raw = _stored(r, msg.raw_ref, msg.message_id)
        if raw is None:
            warnings.append(f"The original of message {msg.message_id} is no longer stored.")
            continue
        if msg.raw_sha256 is not None and sha256_hex(raw) != msg.raw_sha256:
            warnings.append(f"The stored original of message {msg.message_id} does not match the hash "
                            "taken when it was received.")
        files[f"originals/{_file_name(msg.message_id)}.json"] = raw.encode()
    return files, warnings


def _picture_name(att: Attachment) -> str:
    extension = {"image/png": "png", "image/webp": "webp", **AUDIO_TYPES}.get(att.mime, "jpg")
    return f"originals/{att.sha256}.{extension}"


def _file_name(message_id: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_-]", "_", message_id)[:100]
    # an ID that had to be changed could clash with another one
    return name if name == message_id else f"{name}_{sha256_hex(message_id)[:8]}"


def _text_checks(inbound: Sequence[NormalizedMessage], events: Sequence[IndicatorsExtracted]) -> tuple[int, list[str]]:
    """How many texts Module 3 hashed as it read them, and those that no longer match."""
    known = {m.message_id: {sha256_hex(m.text), *(a.sha256 for a in m.attachments)} for m in inbound}
    taken = [(i.source_message_id, i.source_sha256) for e in events for i in e.indicators if i.source_message_id in known]
    bad = {mid for mid, digest in taken if digest not in known[mid]}
    return len({mid for mid, _ in taken}), [
        f"The text of message {mid} is not the text its details were taken from." for mid in sorted(bad)]


def make_pack(r: redis.Redis, conversation_id: str, *, officer_id: str, at: datetime) -> Pack:
    """KeyError when the conversation is unknown, ValueError when it is too large for one pack."""
    entries, unread = _collect(r, conversation_id)
    # a connector may publish the same message twice: the record keeps both, the report shows one
    inbound = list({e.model.message_id: e.model for e in reversed(entries)
                    if isinstance(e.model, NormalizedMessage) and e.model.author_role == "suspect"}.values())[::-1]
    if not inbound:
        raise KeyError(conversation_id)

    records, chain = [], GENESIS_HASH
    for seq, e in enumerate(entries, 1):
        digest = sha256_hex(e.payload)
        chain = chain_link(chain, digest)
        records.append(Record(seq=seq, stream=e.stream, entry_id=e.entry_id, payload=e.payload,
                              sha256=digest, chain=chain))
    originals, warnings = _originals(r, inbound)
    warnings = unread + warnings
    texts, text_warnings = _text_checks(inbound, [e.model for e in entries if isinstance(e.model, IndicatorsExtracted)])
    warnings += text_warnings

    first = inbound[0]
    facts = dict(
        pack_id=new_id("pack"), conversation_id=conversation_id, case_ref=first.case_ref,
        engagement_id=first.engagement_id, platform=first.platform,
        account=first.sender.display_name or first.sender.handle or first.sender.platform_user_id,
        simulated=any(m.simulated for m in inbound), created_by=officer_id, created_at=at,
        record_count=len(records), chain_head=chain, warnings=warnings,
    )
    files = {"records.jsonl": "".join(rec.model_dump_json() + "\n" for rec in records).encode(), **originals}
    hashes = {name: sha256_hex(content) for name, content in files.items()}
    compared = _compared(sum(name.endswith(".json") for name in originals), len(inbound), texts)
    files["report.html"] = _report(PackFacts(**facts), entries, inbound, hashes, compared).encode()
    files["certificate-details.html"] = _certificate(PackFacts(**facts), hashes).encode()
    manifest = Manifest(**facts, files={name: sha256_hex(content) for name, content in files.items()})
    files["manifest.json"] = manifest.model_dump_json(indent=2).encode()

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    if len(files) > MAX_FILES or max(sum(map(len, files.values())), len(out.getvalue())) > MAX_UNPACKED:
        raise ValueError("this chat is too large for one evidence pack")
    info = PackInfo(**facts, manifest_sha256=sha256_hex(files["manifest.json"]), zip_sha256=sha256_hex(out.getvalue()))
    r.hset(PACKS_KEY, info.pack_id, info.model_dump_json())
    return Pack(out.getvalue(), info)


def issued_packs(r: redis.Redis) -> list[PackInfo]:
    """Newest first."""
    packs = [PackInfo.model_validate_json(raw) for raw in r.hvals(PACKS_KEY)]
    return sorted(packs, key=lambda p: (p.created_at, p.pack_id), reverse=True)


# --- checking a pack -----------------------------------------------------------------------

def check_pack(r: redis.Redis, data: bytes) -> PackCheck:
    """ValueError when ``data`` is not a pack at all."""
    files, problems = _unzip(data)
    try:
        manifest = Manifest.model_validate_json(files.get("manifest.json") or b"")
    except ValidationError:
        raise ValueError(NOT_A_PACK) from None
    for name in sorted(manifest.files.keys() | files.keys() - {"manifest.json"}):
        if name not in files:
            problems.append(f"{name} is missing.")
        elif name not in manifest.files:
            problems.append(f"{name} was added.")
        elif files[name] is not None and sha256_hex(files[name]) != manifest.files[name]:
            problems.append(f"{name} was changed.")
    if files.get("records.jsonl") is not None:  # else it is already reported as missing or damaged
        problems += _check_records(files["records.jsonl"], manifest)

    raw = r.hget(PACKS_KEY, manifest.pack_id)
    issued = PackInfo.model_validate_json(raw) if raw else None
    if issued is not None and issued.manifest_sha256 != sha256_hex(files["manifest.json"]):
        problems.append("The list of hashes in this file is not the one we issued.")
    status = "changed" if problems else "intact" if issued else "unknown"
    # for a known pack, show what we recorded and not what the file claims
    return PackCheck(status=status, problems=problems, pack=PackFacts(**(issued or manifest).model_dump()))


def _unzip(data: bytes) -> tuple[dict[str, bytes | None], list[str]]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except Exception:  # hostile input: zipfile raises many different errors
        raise ValueError(NOT_A_PACK) from None
    with z:
        entries = z.infolist()
        if len(entries) > MAX_FILES or sum(i.file_size for i in entries) > MAX_UNPACKED:
            raise ValueError("This file is too large to be an evidence pack.")
        files: dict[str, bytes | None] = {}
        problems = []
        for i in entries:
            if i.filename in files:
                problems.append(f"{i.filename} is in the file twice.")
            try:
                files[i.filename] = z.read(i)
            except Exception:
                files[i.filename] = None
                problems.append(f"{i.filename} is damaged and cannot be read.")
    return files, problems


def _check_records(raw: bytes, manifest: Manifest) -> list[str]:
    problems, chain, count = [], GENESIS_HASH, 0
    for count, line in enumerate(raw.splitlines(), 1):
        try:
            rec = Record.model_validate_json(line)
        except ValidationError:
            return [*problems, f"Record {count} cannot be read, so the records after it were not checked."]
        if sha256_hex(rec.payload) != rec.sha256:
            problems.append(f"Record {rec.seq} ({rec.stream}) was changed.")
        if chain_link(chain, rec.sha256) != rec.chain:
            problems.append(f"Record {rec.seq} ({rec.stream}) does not follow the one before it: "
                            "a record is missing, added or moved.")
        chain = rec.chain
    if count != manifest.record_count or chain != manifest.chain_head:
        problems.append(f"The pack was made with {manifest.record_count} records and now has {count}, "
                        "or they are not the same ones.")
    return problems


# --- the pages in the pack -----------------------------------------------------------------

# Suspect text is hostile input: everything dynamic goes through escape(), and the page may
# load and run nothing.
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{title}</title>
<style>
body {{ font: 15px/1.5 "Segoe UI", "Nirmala UI", sans-serif; color: #12304a; max-width: 60rem; margin: 2rem auto; padding: 0 1.5rem; }}
h1 {{ font-size: 1.7rem; margin: 0; }} h2 {{ font-size: 1.15rem; margin: 2rem 0 .5rem; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border: 1px solid #b3c2cb; padding: .4rem .6rem; text-align: left; vertical-align: top; overflow-wrap: anywhere; }}
th {{ background: #e6edf0; }} tr {{ break-inside: avoid; }}
code {{ font: 12px/1.5 Consolas, monospace; overflow-wrap: anywhere; }}
.note {{ color: #586c7c; }} .flag {{ border: 2px solid #b92526; color: #b92526; padding: .5rem .8rem; font-weight: 600; }}
.blank {{ color: #9a6200; }} .text {{ white-space: pre-wrap; }}
</style></head><body>
{body}
</body></html>
"""


def _when(at: datetime) -> str:
    return at.astimezone(IST).strftime("%d %b %Y, %H:%M:%S IST")


def _table(head: Sequence[str], rows: Sequence[Sequence[str]], empty: str) -> str:
    """``rows`` hold HTML that is already escaped."""
    if not rows:
        return f"<p class='note'>{escape(empty)}</p>"
    return ("<table><tr>" + "".join(f"<th>{escape(h)}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows) + "</table>")


def _facts(facts: PackFacts) -> str:
    rows = [("Case", facts.case_ref or "not assigned"), ("Suspect account", facts.account),
            ("Platform", facts.platform), ("Conversation", facts.conversation_id),
            ("Pack", facts.pack_id), ("Made by", facts.created_by), ("Made on", _when(facts.created_at))]
    simulated = ("<p class='flag'>SIMULATED: this chat was made for testing. No real person or account.</p>"
                 if facts.simulated else "")
    return simulated + _table(("Item", "Value"), [(escape(k), escape(v)) for k, v in rows], "")


def _hash_table(hashes: dict[str, str]) -> str:
    return _table(("File", "SHA-256"), [(escape(n), f"<code>{h}</code>") for n, h in hashes.items()], "")


def _compared(originals: int, messages: int, texts: int) -> str:
    """What the checks covered, so that a pack with little to check does not look verified."""
    if originals:
        out = (f"{originals} of {messages} messages {'has' if originals == 1 else 'have'} a stored original "
               "that matched the hash taken when it was received.")
    else:
        out = "No original is stored for this conversation, so none could be compared."
    if texts:
        out += (f" The text of {texts} message{'' if texts == 1 else 's'} was the same as when "
                "its details were extracted.")
    return out


TYPE_NAMES = {"upi_id": "UPI ID", "ifsc": "IFSC code", "url": "Website", "qr_payload": "QR code",
              "person_name": "Name", "claimed_location": "Location"}


def _type_name(kind: str) -> str:
    return TYPE_NAMES.get(kind) or kind.replace("_", " ").capitalize()


def _report(facts: PackFacts, entries: Sequence[_Entry], inbound: Sequence[NormalizedMessage],
            hashes: dict[str, str], compared: str) -> str:
    def of(model: type) -> list:
        return [e.model for e in entries if isinstance(e.model, model)]

    drafts = {d.draft_id: d for d in of(DraftPending)}
    requests = {q.request_id: q for q in of(OutboundRequest)}
    chat = transcript(facts.conversation_id, [("0-0", m) for m in inbound],
                      [("0-0", q) for q in requests.values()], [("0-0", d) for d in of(DeliveryReceipt)])
    pictures = {m.message_id: m.attachments for m in inbound}
    number = {item.message_id: str(n) for n, item in enumerate(chat, 1)}

    chat_rows = []
    for item in chat:
        text = f"<div class='text'>{escape(item.text)}</div>"
        text += "".join(f"<div class='note'>{escape(a)}</div>" for a in item.attached)
        text += "".join(f"<div class='note'>File: <code>{escape(_picture_name(a))}</code></div>"
                        for a in pictures.get(item.message_id, ()))
        if item.kind == "suspect":
            who, approved = escape(facts.account), ""
        else:
            draft = drafts.get(requests[item.message_id].decision_trace_id)
            who = "Officer" if item.kind == "investigator" else "AI, approved by an officer"
            approved = escape(item.approved_by or "")
            if draft is not None and draft.text != item.text:
                text += f"<div class='note'>The officer edited this. The AI wrote: {escape(draft.text)}</div>"
            if item.delivery_status:
                approved += f"<br>{escape(item.delivery_status)}" + (
                    f": {escape(item.delivery_reason)}" if item.delivery_reason else "")
        chat_rows.append((number[item.message_id], _when(item.at), who, text, approved))

    found = {i.indicator_id: i for e in of(IndicatorsExtracted) for i in e.indicators}
    found_rows = [(escape(_type_name(i.type)), escape(i.value), f"Message {number.get(i.source_message_id, '?')}",
                   "Heard in a voice note" if i.detector.startswith("voice.") else
                   {"observed": "Written by the suspect", "claim": "Claimed by the suspect",
                    "inference": "Worked out by the system"}[i.cls]) for i in found.values()]

    verdicts = {v.hit_id: v for v in of(MatchDecision)}
    match_rows = []
    for hit in {h.hit_id: h for h in of(CorrelationHit)}.values():
        other = hit.b if hit.a.conversation_id == facts.conversation_id else hit.a
        verdict = verdicts.get(hit.hit_id)
        match_rows.append((
            ", ".join(escape(f"{_type_name(s.type)}: {s.value}") for s in hit.shared),
            f"{escape(other.account)}<br><code>{escape(other.conversation_id)}</code>",
            escape(f"{verdict.decision.capitalize()} by {verdict.officer_id}" if verdict else "Not reviewed yet"),
            escape(hit.caveat)))

    rejected = [(_when(d.decided_at), escape(drafts[d.draft_id].text) if d.draft_id in drafts else "",
                 escape(d.officer_id), escape(d.reason or "")) for d in of(DraftDecision) if d.action == "reject"]
    commands = [(_when(c.issued_at), escape(c.command.value), escape(c.issued_by), escape(c.reason or ""))
                for c in of(CaseControl)]
    warnings = "".join(f"<p class='flag'>{escape(w)}</p>" for w in facts.warnings) or f"<p>{escape(compared)}</p>"
    pages = [(f"Message {number[m.message_id]}", f"<code>{escape(m.raw_sha256)}</code>") for m in inbound
             if m.raw_sha256 and not (m.raw_ref or "").startswith("redis:")]

    body = f"""<h1>Evidence report</h1>
<p class='note'>Restricted. For the investigating officer.</p>
{_facts(facts)}
<h2>Checks when the pack was made</h2>
{warnings}
<h2>Conversation</h2>
{_table(("#", "Time", "From", "Text", "Approval and delivery"), chat_rows, "No messages.")}
<h2>Details found in the suspect's messages</h2>
{_table(("Type", "Value", "Source", "Basis"), found_rows, "None yet.")}
<h2>Matches with other conversations</h2>
<p class='note'>A match is a lead for an officer to check. It does not prove who anyone is.</p>
{_table(("Shared detail", "Other account", "Officer's decision", "Caution"), match_rows, "None.")}
<h2>AI replies an officer rejected</h2>
{_table(("Time", "Draft", "Officer", "Reason"), rejected, "None.")}
<h2>Officer commands on this operation</h2>
{_table(("Time", "Command", "Officer", "Reason"), commands, "None.")}
<h2>Files behind this report</h2>
<p>records.jsonl holds {facts.record_count} records. Last chain value: <code>{facts.chain_head}</code></p>
{_hash_table(hashes)}
{"<p>Web pages saved by the browser agent are kept on the computer that ran it. Their hashes:</p>"
 + _table(("Source", "SHA-256"), pages, "") if pages else ""}
<p class='note'>To see whether this pack was changed, open Evidence on the dashboard and choose Check a pack.</p>"""
    return PAGE.format(title=f"Evidence report {escape(facts.pack_id)}", body=body)


def _certificate(facts: PackFacts, hashes: dict[str, str]) -> str:
    blank = "<span class='blank'>To be filled in by the person signing</span>"
    rows = [
        ("Name, parent or spouse, address or office", blank),
        ("Device or source the record came from", f"Server running Thoondil. Make, model, colour, serial number and "
                                                  f"other device IDs: {blank}"),
        ("Lawful control, regular use and working condition of the device", blank),
        ("Owned, maintained, managed or operated by the signatory", blank),
        ("Hash algorithm", "SHA-256"),
        ("Hash values of the electronic records", "See the table below. It can be enclosed as the hash report."),
        ("Signature, date, time (IST, 24 hours) and place", blank),
    ]
    body = f"""<h1>Details for the section 63(4) certificate</h1>
<p>These facts help to fill in the certificate in the Schedule to the Bharatiya Sakshya Adhiniyam, 2023.
<strong>This page is not the certificate.</strong> Use the official form, and have a legal officer check it.</p>
{_facts(facts)}
<h2>Part A: the person producing the record</h2>
{_table(("The form asks for", "From this pack"), [(escape(k), v) for k, v in rows], "")}
<h2>Part B: the expert</h2>
<p>The expert identifies the device again and states the hash values after computing them independently.
Any SHA-256 tool gives the same values for the files below.</p>
<h2>Hash values</h2>
{_hash_table(hashes)}"""
    return PAGE.format(title=f"Certificate details {escape(facts.pack_id)}", body=body)
