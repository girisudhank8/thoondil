"""QR codes in pictures a suspect sends. The picture is hostile input: only plain photo
formats are opened, and a small file that unpacks into a huge picture is refused."""

from __future__ import annotations

import io
import logging

import zxingcpp
from PIL import Image

log = logging.getLogger(__name__)
FORMATS = ("JPEG", "PNG", "WEBP")
MAX_PIXELS = 40_000_000
MAX_CODES = 10
MAX_CHARS = 500  # a payment code is well under this


def read_qr(data: bytes) -> list[str]:
    """The text of every QR code in the picture; empty when there is none or it cannot be read."""
    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as picture:  # reads the header only
            if picture.width * picture.height > MAX_PIXELS:
                return []
            if picture.has_transparency_data:  # see-through pixels are often stored as black
                rgba = picture.convert("RGBA")
                grey = Image.new("L", rgba.size, 255)
                grey.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
            else:
                grey = picture.convert("L")
        codes = zxingcpp.read_barcodes(grey, formats=zxingcpp.BarcodeFormat.QRCode,
                                       text_mode=zxingcpp.TextMode.Plain)
    except Exception as exc:  # broken pictures raise many different errors, and none may stop the bot
        log.info("could not read a picture: %s", type(exc).__name__)
        return []
    return list(dict.fromkeys(c.text[:MAX_CHARS] for c in codes[:MAX_CODES] if c.text))
