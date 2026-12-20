"""PromptPay QR payload (EMVCo / Bank of Thailand Thai QR Payment)."""
from __future__ import annotations

import base64
import io
from decimal import Decimal


def _tlv(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def crc16(data: str) -> str:
    crc = 0xFFFF
    for b in data.encode("ascii"):
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


def payload(target: str, amount: Decimal | None = None) -> str:
    digits = "".join(ch for ch in target if ch.isdigit())
    if len(digits) == 10 and digits.startswith("0"):       # mobile number
        acct = _tlv("01", "0066" + digits[1:])
    elif len(digits) == 13:                                 # tax ID / citizen ID
        acct = _tlv("02", digits)
    elif len(digits) == 15:                                 # e-wallet
        acct = _tlv("03", digits)
    else:
        raise ValueError("PromptPay ID must be a mobile number, a 13-digit tax ID or a 15-digit e-wallet ID")
    data = _tlv("00", "01") + _tlv("01", "12" if amount else "11")
    data += _tlv("29", _tlv("00", "A000000677010111") + acct)
    data += _tlv("53", "764")
    if amount:
        data += _tlv("54", f"{Decimal(amount):.2f}")
    data += _tlv("58", "TH")
    data += "6304"
    return data + crc16(data)


def qr_data_uri(target: str, amount: Decimal | None = None) -> str:
    import qrcode
    from qrcode.image.svg import SvgPathImage

    img = qrcode.make(payload(target, amount), image_factory=SvgPathImage, box_size=10, border=1)
    buf = io.BytesIO()
    img.save(buf)
    return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()
