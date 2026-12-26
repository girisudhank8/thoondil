"""Photos sent to the Telegram bot: kept as received, and any QR code in them read."""

import base64
import io
import json

import httpx
import pytest
import zxingcpp
from PIL import Image

from app.models.engagement import EngagementRow
from app.modules.connectors.qr import read_qr
from app.modules.connectors.telegram import MAX_FILE_BYTES, BotApi, TelegramConnector
from app.schemas import EngagementState, NormalizedMessage, decode, sha256_hex, topics
from factories import T0

ROW = EngagementRow("eng_1", "TNCCPS/2026/0001", EngagementState.ACTIVE, platform="telegram")
UPI_QR = "upi://pay?pa=quickdeals@okaxis&pn=Quick%20Deals&am=500"


def qr_image(*payloads, fmt="PNG"):
    """A picture like a phone would send: the codes on a larger background."""
    codes = [memoryview(zxingcpp.create_barcode(p, zxingcpp.BarcodeFormat.QRCode).to_image(scale=4)) for p in payloads]
    side = max([400, *(c.shape[0] for c in codes)]) + 40
    page = Image.new("RGB", (side * max(len(codes), 1), side), "#f4efe6")
    for n, code in enumerate(codes):
        page.paste(Image.frombytes("L", code.shape[::-1], code.tobytes()), (side * n + 20, 20))
    out = io.BytesIO()
    page.save(out, fmt)
    return out.getvalue()


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_reads_a_qr_code_from_a_photo(fmt):
    assert read_qr(qr_image(UPI_QR, fmt=fmt)) == [UPI_QR]


def test_reads_several_codes_and_a_plain_photo_has_none():
    assert sorted(read_qr(qr_image(UPI_QR, "https://fast-loan.example"))) == ["https://fast-loan.example", UPI_QR]
    assert read_qr(qr_image()) == []


@pytest.mark.parametrize("data", [b"", b"not an image", b"\x89PNG\r\n\x1a\nbroken", b"GIF89a" + b"\0" * 40])
def test_a_file_that_is_not_a_picture_has_no_codes(data):
    assert read_qr(data) == []


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_a_huge_picture_is_not_unpacked():
    out = io.BytesIO()
    Image.new("1", (12_000, 12_000)).save(out, "PNG")  # tiny file, 144 million pixels
    assert len(out.getvalue()) < 100_000
    assert read_qr(out.getvalue()) == []


def test_a_very_long_code_is_cut():
    [text] = read_qr(qr_image("https://x.example/" + "a" * 900))
    assert len(text) == 500


class FakeTelegram:
    def __init__(self, files=None):
        self.updates, self.files, self.downloads = [], files or {}, []

    def __call__(self, request):
        path = request.url.path
        if path.startswith("/file/botTOKEN/"):
            self.downloads.append(path)
            content = self.files[path.rsplit("/", 1)[-1]]
            return content if isinstance(content, httpx.Response) else httpx.Response(200, content=content)
        method, body = path.rsplit("/", 1)[-1], json.loads(request.content or b"{}")
        result = {"getMe": {"id": 99}, "getFile": {} if body.get("file_id") == "gone" else {"file_path": f"photos/{body.get('file_id')}"},
                  "getUpdates": [u for u in self.updates if u["update_id"] >= body.get("offset", 0)]}[method]
        return httpx.Response(200, json={"ok": True, "result": result})


def receive(r, message, **files):
    tg = FakeTelegram(files)
    tg.updates = [{"update_id": 1, "message": {
        "message_id": 7, "date": 1766570400, "chat": {"id": 555, "type": "private"},
        "from": {"id": 555, "is_bot": False, "first_name": "HR"}, **message}}]
    api = BotApi("TOKEN", httpx.Client(transport=httpx.MockTransport(tg)), sleep=lambda s: None)
    TelegramConnector(r, api, ROW, clock=lambda: T0).poll()
    [msg] = [decode(f, NormalizedMessage) for _, f in r.xrange(topics.MSG_INBOUND)]
    return msg, tg


def photo(*sizes):
    return {"photo": [{"file_id": name, "file_size": size, "width": w, "height": w} for name, size, w in sizes]}


def test_the_largest_photo_is_kept_and_its_qr_read(r):
    image = qr_image(UPI_QR, fmt="JPEG")
    msg, tg = receive(r, {**photo(("small", 900, 90), ("big", len(image), 800)), "caption": "Scan and pay"}, big=image)
    [att] = msg.attachments
    assert msg.text == "Scan and pay"
    assert (att.type, att.mime, att.size, att.sha256, att.qr) == ("photo", "image/jpeg", len(image), sha256_hex(image), [UPI_QR])
    store, _, field = att.ref.removeprefix("redis:").rpartition(":")
    assert base64.b64decode(r.hget(store, field)) == image
    assert len(tg.downloads) == 1


def test_a_picture_sent_as_a_file_is_read_too(r):
    image = qr_image(UPI_QR)
    msg, _ = receive(r, {"document": {"file_id": "doc", "file_size": len(image), "mime_type": "image/png"}}, doc=image)
    assert (msg.attachments[0].mime, msg.attachments[0].qr) == ("image/png", [UPI_QR])


def test_other_files_are_never_downloaded(r):
    msg, tg = receive(r, {"document": {"file_id": "apk", "file_size": 10, "mime_type": "application/vnd.android.package-archive"}})
    assert (msg.attachments, tg.downloads) == ([], [])


def test_a_photo_that_cannot_be_fetched_does_not_lose_the_message(r):
    msg, _ = receive(r, {**photo(("big", 100, 800)), "caption": "Scan and pay"}, big=httpx.Response(404))
    assert (msg.text, msg.attachments, msg.not_kept) == ("Scan and pay", [], ["photo"])


def test_a_download_stops_at_the_size_limit(r):
    """Telegram's file_size is a claim; the limit holds for what really arrives."""
    msg, _ = receive(r, photo(("big", 100, 800)), big=b"x" * (MAX_FILE_BYTES + 1))
    assert msg.attachments == []


def test_the_token_is_not_in_a_download_error(r, caplog):
    receive(r, photo(("big", 100, 800)), big=httpx.Response(500))
    assert "TOKEN" not in caplog.text


def test_an_answer_without_a_file_path_does_not_lose_the_message(r):
    """Telegram leaves file_path out when it cannot offer the file."""
    msg, _ = receive(r, {**photo(("gone", 100, 800)), "caption": "Pay here now"})
    assert (msg.text, msg.attachments, msg.not_kept) == ("Pay here now", [], ["photo"])


@pytest.mark.parametrize("limit", ["MAX_CHAT_BYTES", "MAX_ALL_BYTES"])
def test_one_sender_cannot_fill_the_storage(r, monkeypatch, limit):
    monkeypatch.setattr(f"app.modules.connectors.telegram.{limit}", 150)
    tg = FakeTelegram({"one": b"a" * 100, "two": b"b" * 100})
    api = BotApi("TOKEN", httpx.Client(transport=httpx.MockTransport(tg)), sleep=lambda s: None)
    connector = TelegramConnector(r, api, ROW, clock=lambda: T0)
    for n, name in enumerate(["one", "two", "one"], 1):  # the last one is already stored and takes no more room
        tg.updates.append({"update_id": n, "message": {
            "message_id": n, "date": 1766570400, "chat": {"id": 555, "type": "private"},
            "from": {"id": 555, "is_bot": False, "first_name": "HR"}, **photo((name, 100, 800))}})
        connector.poll()
    msgs = [decode(f, NormalizedMessage) for _, f in r.xrange(topics.MSG_INBOUND)]
    assert [(len(m.attachments), m.not_kept) for m in msgs] == [(1, []), (0, ["photo"]), (1, [])]


@pytest.mark.parametrize("background", ["transparent", "palette"])
def test_a_code_on_a_transparent_background_is_read(background):
    code = Image.open(io.BytesIO(qr_image(UPI_QR))).convert("L").point(lambda v: 255 if v > 128 else 0)
    black = Image.new("L", code.size, 0)
    picture = Image.merge("RGBA", [black, black, black, code.point(lambda v: 255 - v)])
    if background == "palette":
        picture = picture.quantize(2)
    out = io.BytesIO()
    picture.save(out, "PNG")
    assert read_qr(out.getvalue()) == [UPI_QR]
