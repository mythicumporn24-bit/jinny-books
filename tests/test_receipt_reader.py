import json
from decimal import Decimal

import pytest

from app import bot, receipt_reader as rr
from app import models as m
from app.config import settings

THAI_RECEIPT = """
บริษัท สตูดิโอ แสงดี จำกัด
123 ถนนสุขุมวิท กรุงเทพฯ
เลขประจำตัวผู้เสียภาษี 0-1055-61234-56-7
ใบเสร็จรับเงิน/ใบกำกับภาษี
เลขที่ RC6912-0045            วันที่ 18/12/2569
ลูกค้า บริษัท ตัวอย่าง จำกัด
เลขประจำตัวผู้เสียภาษี 0105500000001
ค่าเช่าสตูดิโอ 1 วัน                         10,000.00
รวมเป็นเงิน                                 10,000.00
ภาษีมูลค่าเพิ่ม 7%                              700.00
จำนวนเงินรวมทั้งสิ้น                          10,700.00
"""

EN_RECEIPT = """
GADGET STORE CO., LTD.
Tax ID: 0105561111111
TAX INVOICE (ABB)  No. TX-88812
Date 5 Dec 2026
USB-C cable x2        590.00
Subtotal              551.40
VAT 7%                 38.60
TOTAL                 590.00
"""


def test_parse_thai_receipt():
    info = rr.parse_text(THAI_RECEIPT, own_tax_id="0105500000001")
    assert info["amount"] == "10700.00"
    assert info["vat_amount"] == "700.00"
    assert info["date"] == "2026-12-18"
    assert info["tax_id"] == "0105561234567"  # the seller, not us
    assert info["tax_invoice_no"] == "RC6912-0045"
    assert info["vendor"].startswith("บริษัท สตูดิโอ แสงดี")
    assert info["kind"] == "receipt"


def test_parse_english_receipt():
    info = rr.parse_text(EN_RECEIPT)
    assert info["amount"] == "590.00"
    assert info["vat_amount"] == "38.60"
    assert info["date"] == "2026-12-05"
    assert info["tax_invoice_no"] == "TX-88812"
    assert info["vendor"] == "GADGET STORE CO., LTD."


def test_thai_digits_and_month_names():
    info = rr.parse_text("ร้านกาแฟดี\n๓ ธ.ค. ๒๕๖๙\nยอดสุทธิ ๑๒๐.๐๐")
    assert info["amount"] == "120.00" and info["date"] == "2026-12-03"


def test_slip_and_tawi_detected():
    assert rr.detect_kind("โอนเงินสำเร็จ\nจำนวนเงิน 5,000.00") == "slip"
    assert rr.detect_kind("หนังสือรับรองการหักภาษี ณ ที่จ่าย ตามมาตรา 50 ทวิ") == "tawi50"


def test_unknown_bytes_read_nothing(monkeypatch):
    monkeypatch.setattr(rr, "ocr_available", lambda: False)
    info = rr.read(b"\xff\xd8\xffnot really a photo", "a.jpg")
    assert info["found"] is False and info["method"] == "none"


@pytest.fixture
def receipt_pdf():
    pytest.importorskip("weasyprint")
    pytest.importorskip("pypdf")
    from weasyprint import HTML
    body = "".join(f"<p>{ln}</p>" for ln in THAI_RECEIPT.strip().splitlines())
    return HTML(string=f"<html><body style='font-family:Sarabun'>{body}</body></html>").write_pdf()


def test_read_text_pdf(receipt_pdf):
    info = rr.read(receipt_pdf, "r.pdf", own_tax_id="0105500000001")
    assert info["method"] == "pdf_text" and info["found"]
    assert Decimal(info["amount"]) == Decimal("10700.00")
    assert Decimal(info["vat_amount"]) == Decimal("700.00")


def test_chat_receipt_offers_expense(db, staff, receipt_pdf):
    import json as _j
    from app import services as s
    from app.channels import line
    line.OUTBOX.clear()
    s.link_account(db, staff.link_code, "line", "US", private_chat_id="US")
    ctx = bot.Ctx(db, "line", "US", "US", True, "US")
    bot.on_file(ctx, receipt_pdf, "bill.pdf")
    up = db.query(m.PendingUpload).order_by(m.PendingUpload.id.desc()).first()
    ctx2 = bot.Ctx(db, "line", "US", "US", True, "US")
    bot.on_action(ctx2, f"img:{up.id}:receipt")
    out = _j.dumps(ctx2.out, ensure_ascii=False)
    assert "aiexp:" in out and "10,700.00" in out
    item = db.query(m.ReceiptInbox).order_by(m.ReceiptInbox.id.desc()).first()
    ctx3 = bot.Ctx(db, "line", "US", "US", True, "US")
    bot.on_action(ctx3, f"aiexp:{item.id}")
    e = db.get(m.Expense, item.expense_id)
    assert e.total == Decimal("10700.00") and e.vat_amount == Decimal("700.00")
    assert e.vendor_tax_id == "0105561234567" and e.receipt_path == item.path
    assert (settings.files_dir / e.receipt_path).exists()
    json.loads(item.extracted)
