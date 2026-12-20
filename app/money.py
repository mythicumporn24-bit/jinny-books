"""Money and date helpers: rounding, Thai baht in words, Buddhist-era dates."""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def D(v) -> Decimal:
    if v is None or v == "":
        return ZERO
    if isinstance(v, Decimal):
        return v
    if isinstance(v, str):
        v = v.replace(",", "").replace("฿", "").strip()
    return Decimal(str(v))


def r2(v) -> Decimal:
    return D(v).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(v, decimals: bool = True) -> str:
    v = r2(v)
    return f"{v:,.2f}" if decimals else f"{v:,.0f}"


# ---------------------------------------------------------------------------
# Thai number words (BAHTTEXT)
_DIGITS = ["ศูนย์", "หนึ่ง", "สอง", "สาม", "สี่", "ห้า", "หก", "เจ็ด", "แปด", "เก้า"]
_PLACES = ["", "สิบ", "ร้อย", "พัน", "หมื่น", "แสน"]


def _read_group(n: int, has_higher: bool) -> str:
    """Read 0..999999 in Thai. has_higher: a higher (ล้าน) group precedes it."""
    if n == 0:
        return ""
    s = str(n)
    out = []
    length = len(s)
    for i, ch in enumerate(s):
        d = int(ch)
        place = length - i - 1
        if d == 0:
            continue
        if place == 1 and d == 1:
            out.append("สิบ")
        elif place == 1 and d == 2:
            out.append("ยี่สิบ")
        elif place == 0 and d == 1 and (length > 1 or has_higher):
            out.append("เอ็ด")
        else:
            out.append(_DIGITS[d] + _PLACES[place])
    return "".join(out)


def thai_number_words(n: int) -> str:
    if n == 0:
        return "ศูนย์"
    groups = []
    while n > 0:
        groups.append(n % 1_000_000)
        n //= 1_000_000
    groups.reverse()
    out = ""
    for idx, g in enumerate(groups):
        out += _read_group(g, has_higher=idx > 0)
        if idx < len(groups) - 1:
            out += "ล้าน"
    return out


def bahttext(amount) -> str:
    """101.50 -> 'หนึ่งร้อยเอ็ดบาทห้าสิบสตางค์'."""
    amount = r2(amount)
    neg = amount < 0
    amount = abs(amount)
    baht = int(amount)
    satang = int((amount - baht) * 100)
    text = ""
    if baht > 0:
        text = thai_number_words(baht) + "บาท"
    if satang > 0:
        text += thai_number_words(satang) + "สตางค์"
    elif baht > 0:
        text += "ถ้วน"
    else:
        text = "ศูนย์บาทถ้วน"
    return ("ลบ" + text) if neg else text


# ---------------------------------------------------------------------------
# English amount words
_ONES = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
         "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _en_below_1000(n: int) -> str:
    parts = []
    if n >= 100:
        parts.append(_ONES[n // 100] + " hundred")
        n %= 100
    if n >= 20:
        parts.append(_TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else ""))
    elif n > 0:
        parts.append(_ONES[n])
    return " ".join(parts)


def english_number_words(n: int) -> str:
    if n == 0:
        return "zero"
    scales = ["", " thousand", " million", " billion"]
    parts = []
    i = 0
    while n > 0:
        chunk = n % 1000
        if chunk:
            parts.append(_en_below_1000(chunk) + scales[i])
        n //= 1000
        i += 1
    return " ".join(reversed(parts))


def english_baht_words(amount) -> str:
    amount = r2(amount)
    baht = int(amount)
    satang = int((amount - baht) * 100)
    text = english_number_words(baht).capitalize() + " baht"
    if satang:
        text += " and " + english_number_words(satang) + " satang"
    else:
        text += " only"
    return text


# ---------------------------------------------------------------------------
# Dates
TH_MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม",
             "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
TH_MONTHS_SHORT = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
EN_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
             "October", "November", "December"]


def thai_date(d: dt.date | None, short: bool = False) -> str:
    if not d:
        return ""
    months = TH_MONTHS_SHORT if short else TH_MONTHS
    return f"{d.day} {months[d.month - 1]} {d.year + 543}"


def en_date(d: dt.date | None) -> str:
    if not d:
        return ""
    return f"{d.day} {EN_MONTHS[d.month - 1]} {d.year}"


def date_for(d: dt.date | None, lang: str) -> str:
    return thai_date(d) if lang == "th" else en_date(d)


def month_name(month: int, lang: str) -> str:
    return TH_MONTHS[month - 1] if lang == "th" else EN_MONTHS[month - 1]


def parse_date(s: str | None) -> dt.date | None:
    """Accept YYYY-MM-DD, DD/MM/YYYY (BE or CE)."""
    if not s:
        return None
    s = s.strip()
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        pass
    for sep in ("/", "-", "."):
        parts = s.split(sep)
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            d, m, y = (int(p) for p in parts)
            if y < 100:
                y += 2000
            if y > 2400:
                y -= 543
            try:
                return dt.date(y, m, d)
            except ValueError:
                return None
    return None
