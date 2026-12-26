"""Telegram bot connector: private chats in, officer-approved replies out."""

from __future__ import annotations

import base64
import json
import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx
import redis

from app.models.engagement import EngagementRow
from app.modules.connectors.outbox import SendFailed
from app.modules.connectors.qr import read_qr
from app.modules.connectors.speech import Speech
from app.schemas import (
    AUDIO_TYPES,
    LINK_RE,
    Attachment,
    NormalizedMessage,
    OutboundRequest,
    Sender,
    encode,
    sha256_hex,
    topics,
)

log = logging.getLogger(__name__)
PLATFORM = "telegram"
CHATS = "telegram:chats"  # conversation_id -> chat id, for every chat a suspect started
RAW = "raw:telegram"  # message_id -> the update exactly as received
FILES = "raw:telegram:files"  # SHA-256 -> a picture or recording as received, in base64
FILE_BYTES = "raw:telegram:file_bytes"  # conversation_id -> bytes stored, and "all" for everyone together
ATTEMPTS = 3
MAX_FILE_BYTES = 10_000_000
# shortcut: Redis holds the files in memory, move them to disk or MinIO before raising these
MAX_CHAT_BYTES = 100_000_000
MAX_ALL_BYTES = 1_000_000_000
PICTURES = {"image/jpeg", "image/png", "image/webp"}  # anything else a suspect sends is never downloaded


class BotApi:
    """The Bot API methods used here. The token is part of the URL, so no error
    from this class ever carries the URL."""

    def __init__(self, token: str, client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._base = f"https://api.telegram.org/bot{token}/"
        self._files = f"https://api.telegram.org/file/bot{token}/"
        self._http = client or httpx.Client(timeout=httpx.Timeout(40, connect=10))
        self._sleep = sleep

    def call(self, method: str, **params: Any) -> Any:
        for attempt in range(1, ATTEMPTS + 1):
            last = attempt == ATTEMPTS
            try:
                resp = self._http.post(self._base + method, json=params)
                body = resp.json()
            except (httpx.ConnectError, httpx.ConnectTimeout):  # never reached Telegram, so trying again is safe
                if last:
                    raise SendFailed("platform_unreachable") from None
                self._sleep(2)
                continue
            except (httpx.HTTPError, ValueError) as exc:
                raise SendFailed("send_unconfirmed", type(exc).__name__) from None
            if body.get("ok"):
                return body["result"]
            if resp.status_code == 429 and not last:
                self._sleep(body.get("parameters", {}).get("retry_after", 1))
                continue
            raise SendFailed("platform_refused", body.get("description"))

    def download(self, file_id: str) -> bytes:
        """SendFailed when the file is gone, unreachable or over ``MAX_FILE_BYTES``."""
        path = self.call("getFile", file_id=file_id).get("file_path")
        if not path:
            raise SendFailed("file_unavailable", "Telegram gave no path")
        data = bytearray()
        try:
            with self._http.stream("GET", self._files + quote(path)) as resp:
                if resp.status_code != 200:
                    raise SendFailed("file_unavailable", f"HTTP {resp.status_code}")
                for chunk in resp.iter_bytes():
                    data += chunk
                    if len(data) > MAX_FILE_BYTES:
                        raise SendFailed("file_too_large")
        except httpx.HTTPError as exc:
            raise SendFailed("file_unavailable", type(exc).__name__) from None
        return bytes(data)


class TelegramConnector:
    def __init__(self, r: redis.Redis, api: BotApi, engagement: EngagementRow, *,
                 clock: Callable[[], datetime], speech: Speech | None = None) -> None:
        self._r = r
        self.api = api
        self._engagement = engagement
        self._clock = clock
        self._speech = speech
        self._bot_id = str(api.call("getMe")["id"])
        self._offset = 0

    def poll(self, wait_s: int = 0) -> int:
        """Publish new messages. Asking for the next offset tells Telegram to forget
        the earlier ones, so that happens only after they are on the stream."""
        updates = self.api.call("getUpdates", offset=self._offset, timeout=wait_s,
                                allowed_updates=["message"])
        for update in updates:
            try:
                self._publish(update)
            except redis.RedisError:
                raise  # not on the stream yet, so ask Telegram for it again
            except Exception as exc:  # one odd update must not end the listening thread
                log.error("skipped Telegram update %s: %s", update["update_id"], type(exc).__name__)
            self._offset = update["update_id"] + 1
        return len(updates)

    def _publish(self, update: dict[str, Any]) -> None:
        message = update.get("message") or {}
        sender = message.get("from") or {}
        chat = message.get("chat") or {}
        text = message.get("text") or message.get("caption") or ""
        # /start (or /start <code>, from a t.me link) is the button that opens the chat,
        # not something the suspect wrote
        if chat.get("type") != "private" or sender.get("is_bot") or text.split()[:1] == ["/start"]:
            return
        conversation_id = f"tg_{self._bot_id}_{chat['id']}"
        message_id = f"msg_{conversation_id}_{message['message_id']}"
        raw = json.dumps(update, ensure_ascii=False, sort_keys=True)
        self._r.hsetnx(RAW, message_id, raw)
        self._r.hset(CHATS, conversation_id, chat["id"])
        attachments, not_kept = self._attachments(message, message_id, conversation_id)
        name = " ".join(filter(None, (sender.get("first_name"), sender.get("last_name"))))
        self._r.xadd(topics.MSG_INBOUND, encode(NormalizedMessage(
            message_id=message_id, case_ref=self._engagement.case_ref,
            engagement_id=self._engagement.id, conversation_id=conversation_id,
            platform=PLATFORM, account_id=self._bot_id, platform_conversation_id=str(chat["id"]),
            direction="inbound", author_role="suspect",
            sender=Sender(platform_user_id=str(sender["id"]), handle=sender.get("username"),
                          display_name=name or None),
            platform_message_id=str(message["message_id"]),
            sent_at=datetime.fromtimestamp(message["date"], timezone.utc),
            received_at=self._clock(), text=text,
            links=[m.group() for m in LINK_RE.finditer(text)],
            attachments=attachments, not_kept=not_kept,
            raw_ref=f"redis:{RAW}:{message_id}", raw_sha256=sha256_hex(raw),
        )))
        log.info("received %s", message_id)

    def _attachments(self, message: dict[str, Any], message_id: str, conversation_id: str) -> tuple[list[Attachment], list[str]]:
        """The photo or recording in the message, kept as received, or its kind when it could not be
        saved. Without it the message still counts."""
        sizes = [p for p in message.get("photo") or [] if p.get("file_size", 0) <= MAX_FILE_BYTES]
        document = message.get("document") or {}
        recording = message.get("voice") or message.get("audio") or {}
        mime = recording.get("mime_type", "audio/ogg")
        if sizes:  # Telegram offers several sizes, and turns every photo into a JPEG
            file_id, mime = max(sizes, key=lambda p: p["width"] * p["height"])["file_id"], "image/jpeg"
        elif document.get("mime_type") in PICTURES:
            file_id, mime = document["file_id"], document["mime_type"]
        elif recording and mime in AUDIO_TYPES and recording.get("file_size", 0) <= MAX_FILE_BYTES:
            file_id = recording["file_id"]
        else:
            return [], ["voice"] if recording else []
        try:
            data = self.api.download(file_id)
            digest = sha256_hex(data)
            self._store(digest, data, conversation_id)
        except SendFailed as exc:
            log.warning("no file for %s: %s", message_id, exc)
            return [], ["voice" if mime in AUDIO_TYPES else "photo"]
        kept = {"mime": mime, "size": len(data), "ref": f"redis:{FILES}:{digest}", "sha256": digest}
        if mime not in AUDIO_TYPES:
            return [Attachment(type="photo", qr=read_qr(data), **kept)], []
        heard = self._speech.transcribe(data, mime) if self._speech else None
        return [Attachment(type="voice", transcript=heard, transcribed_by=self._speech.model if heard else None, **kept)], []

    def _store(self, digest: str, data: bytes, conversation_id: str) -> None:
        """SendFailed when this chat, or all of them together, has used up its room."""
        if self._r.hexists(FILES, digest):
            return
        chat, everyone = (int(n or 0) for n in self._r.hmget(FILE_BYTES, conversation_id, "all"))
        if chat + len(data) > MAX_CHAT_BYTES or everyone + len(data) > MAX_ALL_BYTES:
            raise SendFailed("storage_full")
        self._r.hset(FILES, digest, base64.b64encode(data).decode())
        self._r.hincrby(FILE_BYTES, conversation_id, len(data))
        self._r.hincrby(FILE_BYTES, "all", len(data))

    def knows(self, conversation_id: str) -> bool:
        return bool(self._r.hexists(CHATS, conversation_id))

    def send(self, request: OutboundRequest) -> None:
        self.api.call("sendMessage", chat_id=int(self._r.hget(CHATS, request.conversation_id)),
                      text=request.text)
