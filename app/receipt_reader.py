"""Read a receipt photo or PDF and pull out the details for an expense.

Works in layers, so it still does something useful with no AI at all:

1. Claude (smart mode, when ANTHROPIC_API_KEY is set): reads photos and PDFs, Thai or English.
2. Text PDFs (e-Tax invoices, e-receipts, most supplier PDFs): the text is read with pypdf.
3. Photos with Tesseract OCR installed on the machine (optional, `tesseract` + Thai language data).

Steps 2 and 3 feed the same rule-based parser below. Whatever is found only pre-fills the expense
form or the chat card: a person always checks and saves it.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import logging
import re
import shutil
import subprocess
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

log = logging.getLogger(__name__)

FIELDS = ("kind", "amount", "date", "vendor", "tax_id", "tax_invoice_no", "vat_amount", "wht_amount", "description")

THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")

THAI_MONTHS = {
    "ม.ค.": 1, "มกราคม": 1, "ก.พ.": 2, "กุมภาพันธ์": 2, "มี.ค.": 3, "มีนาคม": 3, "เม.ย.": 4, "เมษายน": 4,
    "พ.ค.": 5, "พฤษภาคม": 5, "มิ.ย.": 6, "มิถุนายน": 6, "ก.ค.": 7, "กรกฎาคม": 7, "ส.ค.": 8, "สิงหาคม": 8,
    "ก.ย.": 9, "กันยายน": 9, "ต.ค.": 10, "ตุลาคม": 10, "พ.ย.": 11, "พฤศจิกายน": 11, "ธ.ค.": 12, "ธันวาคม": 12,
}
EN_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

# Ordered: the first keyword group that appears wins.
TOTAL_KEYS = [
    ["จำนวนเงินรวมทั้งสิ้น", "ยอดรวมทั้งสิ้น", "รวมทั้งสิ้น", "grand total", "total amount", "amount due", "total due"],
    ["ยอดสุทธิ", "ยอดชำระ", "net total", "ชำระทั้งสิ้น", "จำนวนเงินที่ชำระ", "total paid"],
    ["รวมเงิน", "ยอดรวม", "total", "รวม", "จำนวนเงิน", "amount"],
]
NOT_TOTAL = ["subtotal", "sub total", "ก่อนภาษี", "before vat", "ส่วนลด", "discount", "ภาษีมูลค่าเพิ่ม", "vat"]
VAT_KEYS = ["ภาษีมูลค่าเพิ่ม", "vat"]
WHT_KEYS = ["หัก ณ ที่จ่าย", "ภาษีหัก", "withholding", "wht"]
TAXID_KEYS = ["เลขประจำตัวผู้เสียภาษี", "เลขผู้เสียภาษี", "tax id", "tax no", "taxpayer"]
INVNO_KEYS = ["ใบกำกับภาษีเลขที่", "เลขที่ใบกำกับ", "เลขที่ใบเสร็จ", "invoice no", "receipt no", "tax invoice no",
              "เลขที่", "no.", "เลขที่เอกสาร", "doc no"]
VENDOR_HINTS = ["บริษัท", "ห้างหุ้นส่วน", "หจก", "co., ltd", "co.,ltd", "company limited", "limited", "ร้าน", "shop", "store"]
BUYER_HINTS = ["ลูกค้า", "customer", "ผู้ซื้อ", "buyer", "bill to", "sold to"]

AMOUNT_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+\.\d{2}|\d+)(?![\d,]*\d)")
MONEY_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2})(?!\d)")


def _dec(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(",", ""))
    except (InvalidOperation, AttributeError):
        return None


def _year(y: int) -> int:
    if y < 100:
        y = 2500 + y if y >= 60 else 2000 + y  # 69 -> 2569 BE, 26 -> 2026 CE
    if y > 2400:
        y -= 543
    return y


def _mkdate(y: int, mo: int, d: int) -> dt.date | None:
    try:
        out = dt.date(_year(y), mo, d)
    except ValueError:
        return None
    if not (2000 <= out.year <= dt.date.today().year + 1):
        return None
    return out


def find_date(text: str) -> dt.date | None:
    low = text.lower()
    found: list[dt.date] = []
    for mo_ in re.finditer(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", low):
        d = _mkdate(int(mo_.group(1)), int(mo_.group(2)), int(mo_.group(3)))
        if d:
            found.append(d)
    for mo_ in re.finditer(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})(?!\d)", low):
        d = _mkdate(int(mo_.group(3)), int(mo_.group(2)), int(mo_.group(1)))
        if d:
            found.append(d)
    names = sorted(list(THAI_MONTHS) + list(EN_MONTHS), key=len, reverse=True)
    pat = "|".join(re.escape(n) for n in names)
    for mo_ in re.finditer(rf"(?<!\d)(\d{{1,2}})\s*({pat})[a-z]*\.?\s*(\d{{2,4}})(?!\d)", low):
        name = mo_.group(2)
        month = THAI_MONTHS.get(name) or EN_MONTHS.get(name[:3])
        d = _mkdate(int(mo_.group(3)), month, int(mo_.group(1))) if month else None
        if d:
            found.append(d)
    return found[0] if found else None


def _amounts(line: str) -> list[Decimal]:
    out = []
    for mo_ in MONEY_RE.finditer(line):
        v = _dec(mo_.group(1))
        if v is not None:
            out.append(v)
    return out


# Above/below-line Thai vowels and tone marks. PDFs and OCR often drop or swap these, so keyword
# matching ignores them (and treats ำ as า): "ภาษีมูลค่าเพิ่ม" and "ภาษีม้ลค่าเพิ่ม" both match.
_MARKS = dict.fromkeys(map(ord, "\u0e31\u0e34\u0e35\u0e36\u0e37\u0e38\u0e39\u0e3a\u0e47\u0e48\u0e49\u0e4a\u0e4b\u0e4c\u0e4d\u0e4e"), None)


def fold(s: str) -> str:
    """Lower-case and smooth over how PDFs and OCR mangle Thai. Used only for keyword matching."""
    return s.lower().replace("\u0e33", "\u0e32").translate(_MARKS)


def _has(line: str, keys) -> bool:
    low = fold(line)
    return any(fold(k) in low for k in keys)


def _amount_near(lines: list[str], i: int) -> Decimal | None:
    vals = _amounts(lines[i])
    if not vals and i + 1 < len(lines):
        vals = _amounts(lines[i + 1])
    return vals[-1] if vals else None


def find_total(lines: list[str]) -> Decimal | None:
    for group in TOTAL_KEYS:
        hits = []
        for i, line in enumerate(lines):
            if not _has(line, group):
                continue
            # "total" inside "subtotal", or a VAT line that says "รวม": skip unless a stronger key is present
            if group is TOTAL_KEYS[-1] and _has(line, NOT_TOTAL):
                continue
            v = _amount_near(lines, i)
            if v:
                hits.append(v)
        if hits:
            return max(hits)
    every = [v for line in lines for v in _amounts(line)]
    return max(every) if every else None


def find_vat(lines: list[str], total: Decimal | None) -> Decimal | None:
    for i, line in enumerate(lines):
        if not _has(line, VAT_KEYS) or _has(line, ["รวม vat", "incl", "รวมภาษี", "ไม่รวม", "exclud", "before"]):
            continue
        vals = [v for v in _amounts(line) if v not in (Decimal("7"), Decimal("7.00"))]
        if not vals and i + 1 < len(lines):
            vals = _amounts(lines[i + 1])
        for v in reversed(vals):
            if total is None or v < total * Decimal("0.2"):
                return v
    return None


def vat_by_math(lines: list[str], total: Decimal | None, rate: Decimal = Decimal("7")) -> Decimal | None:
    """No readable VAT line: look for an amount that is exactly the VAT inside the total."""
    if not total:
        return None
    want = (total * rate / (100 + rate)).quantize(Decimal("0.01"))
    for line in lines:
        for v in _amounts(line):
            if abs(v - want) <= Decimal("0.02"):
                return v
    return None


def find_wht(lines: list[str], total: Decimal | None) -> Decimal | None:
    for i, line in enumerate(lines):
        if _has(line, WHT_KEYS):
            vals = [v for v in _amounts(line) if v not in (Decimal(n) for n in (1, 2, 3, 5))]
            for v in reversed(vals):
                if total is None or v < total * Decimal("0.1"):
                    return v
    return None


def find_tax_ids(text: str) -> list[str]:
    ids = []
    for mo_ in re.finditer(r"(?<!\d)(\d(?:[\s\-]?\d){12})(?![\d])", text):
        digits = re.sub(r"\D", "", mo_.group(1))
        if len(digits) == 13 and digits not in ids:
            ids.append(digits)
    return ids


def find_invoice_no(lines: list[str]) -> str:
    for key in INVNO_KEYS:
        for line in lines:
            low = fold(line)
            pos = low.find(fold(key))
            if pos < 0 or _has(line, TAXID_KEYS):
                continue
            rest = low[pos + len(fold(key)):]
            mo_ = re.search(r"([A-Za-z]{0,6}[\-/]?\d[A-Za-z0-9\-/]{2,})", rest)
            if mo_:
                tok = mo_.group(1).strip("-/")
                orig = re.search(re.escape(tok), line, re.I)
                tok = orig.group(0) if orig else tok.upper()
                if len(re.sub(r"\D", "", tok)) != 13 and not find_date(tok):
                    return tok[:50]
    return ""


def find_vendor(lines: list[str]) -> str:
    buyer_zone = False
    for line in lines[:25]:
        if _has(line, BUYER_HINTS):
            buyer_zone = True
            continue
        if not buyer_zone and _has(line, VENDOR_HINTS):
            return _clean_name(line)
    for line in lines[:8]:
        if re.search(r"[A-Za-zก-๙]{3,}", line) and not _has(line, ["ใบเสร็จ", "receipt", "invoice", "ใบกำกับ", "tax", "สำเนา", "ต้นฉบับ", "copy", "original"]):
            return _clean_name(line)
    return ""


def _clean_name(line: str) -> str:
    line = re.sub(r"\s{2,}", " ", line).strip(" :-|")
    # drop a trailing tax ID / phone that sits on the same line
    line = re.sub(r"(เลขประจำตัวผู้เสียภาษี|tax id|โทร|tel).*$", "", line, flags=re.I).strip(" :-|")
    return line[:120]


def detect_kind(text: str) -> str:
    low = fold(text)
    if fold("50 ทวิ") in low or fold("หนังสือรับรองการหักภาษี") in low:
        return "tawi50"
    if any(fold(k) in low for k in ("โอนเงินสำเร็จ", "transfer successful", "รหัสอ้างอิง", "เลขที่รายการ", "transaction id", "จำนวนเงินที่โอน")):
        return "slip"
    return "receipt"


def parse_text(text: str, own_tax_id: str = "") -> dict:
    """Rule-based reading of receipt text (Thai and English)."""
    text = (text or "").translate(THAI_DIGITS)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    total = find_total(lines)
    vat = find_vat(lines, total) or vat_by_math(lines, total)
    wht = find_wht(lines, total)
    ids = [i for i in find_tax_ids(text) if i != (own_tax_id or "").replace("-", "")]
    date = find_date(text)
    info = {
        "kind": detect_kind(text),
        "amount": str(total) if total else "",
        "vat_amount": str(vat) if vat else "",
        "wht_amount": str(wht) if wht else "",
        "date": date.isoformat() if date else "",
        "vendor": find_vendor(lines),
        "tax_id": ids[0] if ids else "",
        "tax_invoice_no": find_invoice_no(lines),
        "description": "",
    }
    return info


# --------------------------------------------------------------------------- text sources
def pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in reader.pages[:3])
    except Exception:  # noqa: BLE001
        log.info("could not read PDF text", exc_info=True)
        return ""


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def _ocr_langs() -> str:
    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=20).stdout
    except Exception:  # noqa: BLE001
        return "eng"
    have = set(out.split())
    return "+".join(x for x in ("tha", "eng") if x in have) or "eng"


def ocr_text(data: bytes, suffix: str = ".jpg") -> str:
    if not ocr_available():
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"in{suffix}"
        src.write_bytes(data)
        try:
            res = subprocess.run(["tesseract", str(src), "stdout", "-l", _ocr_langs(), "--psm", "6"],
                                 capture_output=True, text=True, timeout=90)
            return res.stdout
        except Exception:  # noqa: BLE001
            log.info("OCR failed", exc_info=True)
            return ""


def _is_pdf(data: bytes) -> bool:
    return data[:4] == b"%PDF"


def _is_image(data: bytes) -> bool:
    return (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"))


def _normalise(info: dict) -> dict:
    out = {k: info.get(k, "") for k in FIELDS}
    for k in ("amount", "vat_amount", "wht_amount"):
        v = out.get(k)
        try:
            out[k] = str(Decimal(str(v).replace(",", "")).quantize(Decimal("0.01"))) if v not in ("", None, 0, "0") else ""
        except (InvalidOperation, ValueError):
            out[k] = ""
    d = str(out.get("date") or "")
    if d:
        try:
            out["date"] = dt.date.fromisoformat(d).isoformat()
        except ValueError:
            fd = find_date(d)
            out["date"] = fd.isoformat() if fd else ""
    out["tax_id"] = re.sub(r"\D", "", str(out.get("tax_id") or ""))[:13]
    for k in ("vendor", "tax_invoice_no", "description", "kind"):
        out[k] = str(out.get(k) or "").strip()[:200]
    out["kind"] = out["kind"].lower() or "receipt"
    return out


def read(data: bytes, filename: str = "", own_tax_id: str = "") -> dict:
    """Best effort. Returns the FIELDS plus `method` (claude, pdf_text, ocr or none) and `found` (bool)."""
    from . import ai
    info, method = None, "none"
    if data and ai.enabled():
        try:
            info = ai.extract(data)
            method = "claude" if info else "none"
        except Exception:  # noqa: BLE001
            log.exception("Claude receipt reading failed, trying the offline reader")
            info = None
    if not info and data:
        if _is_pdf(data):
            text = pdf_text(data)
            if text.strip():
                info, method = parse_text(text, own_tax_id), "pdf_text"
        elif _is_image(data):
            text = ocr_text(data, Path(filename).suffix.lower() or ".jpg")
            if text.strip():
                info, method = parse_text(text, own_tax_id), "ocr"
    out = _normalise(info or {})
    out["method"] = method
    out["found"] = bool(out["amount"] or out["vendor"] or out["tax_id"])
    return out


def read_file(path: Path, own_tax_id: str = "") -> dict:
    try:
        data = Path(path).read_bytes()
    except OSError:
        return _normalise({}) | {"method": "none", "found": False}
    return read(data, Path(path).name, own_tax_id)


def to_json(info: dict) -> str:
    return json.dumps(info, ensure_ascii=False)[:4000]


def load(raw: str) -> dict:
    try:
        d = json.loads(raw or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}
