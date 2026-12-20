import csv
import datetime as dt
import io
from decimal import Decimal

import pytest

from app import models as m
from app import reports
from app import services as s

D = Decimal
JAN5 = dt.date(2027, 1, 5)


@pytest.fixture
def january(db, owner, client):
    inv = s.create_document(db, owner, m.INV, client, [("Video production", 1, 100000)], issue_date=dt.date(2027, 1, 2))
    s.confirm_document(db, owner, inv)
    p = s.record_payment(db, owner, inv, D("105000"), received_date=JAN5)
    s.add_expense(db, owner, JAN5, "Camera Rental", 10700, vat_included=True, vendor_tax_id="0000000000002",
                  tax_invoice_no="TI-1")
    s.add_expense(db, owner, JAN5, "Freelance editor", 10000, wht_rate=3, payee_type="individual",
                  vendor_tax_id="0000000000004")
    return inv, p


def test_summarize(db, january):
    sm = reports.summarize(db, dt.date(2027, 1, 1), dt.date(2027, 1, 31))
    assert sm.billed == D("100000.00")
    assert sm.cash_in == D("105000.00")
    assert sm.output_vat == D("7000.00")
    assert sm.input_vat == D("700.00")
    assert sm.vat_payable == D("6300.00")
    assert sm.wht_credit == D("2000.00")
    assert sm.expenses == D("20000.00")
    assert sm.profit == sm.revenue - sm.expenses


def test_sales_tax_rows_include_void(db, owner, january):
    inv, p = january
    rc = p.receipt
    s.void_document(db, owner, rc, "Wrong address")
    s.reissue_receipt(db, owner, p, replaces=rc)
    rows = reports.sales_tax_rows(db, 2027, 1)
    voided = [r for r in rows if r["number"] == rc.number]
    assert voided and voided[0]["vat"] == 0 and voided[0]["total"] == 0
    assert sum(r["vat"] for r in rows) == D("7000.00")


def test_xlsx_and_csv(db, january):
    from openpyxl import load_workbook
    data = reports.export_month_xlsx(db, 2027, 1)
    wb = load_workbook(io.BytesIO(data))
    assert "รายงานภาษีขาย" in wb.sheetnames and "รายงานภาษีซื้อ" in wb.sheetnames
    rows = list(csv.reader(io.StringIO(reports.pnd_attachment_csv(db, 2027, 1, "individual"))))
    assert len(rows) == 2 and rows[1][9] == "300.00"
    assert len(list(csv.reader(io.StringIO(reports.pnd_attachment_csv(db, 2027, 1, "company"))))) == 1


def test_weekly_reports(db, january):
    today = dt.date(2027, 1, 11)
    owner_txt = reports.owner_weekly_report(db, "en", today=today)
    assert "105,000.00" in owner_txt or "107,000.00" in owner_txt
    acc = reports.accountant_weekly_report(db, "th", today=today)
    assert "2,000.00" in acc or "7,000.00" in acc
    staff_txt = reports.staff_weekly_report(db, "th", today=today)
    assert isinstance(staff_txt, str) and staff_txt


@pytest.mark.pdf
def test_render_pdfs(db, owner, client, january):
    from app.pdf import render_pdf
    inv, p = january
    qt = s.create_document(db, owner, m.QT, client, [("Quote item", 2, 5000)], issue_date=JAN5)
    draft = s.create_document(db, owner, m.INV, client, [("Draft item", 1, 1000)], issue_date=JAN5)
    s.confirm_document(db, owner, qt)
    cn = s.create_document(db, owner, m.CN, client, [("discount", 1, 1000)], issue_date=JAN5, ref=p.receipt,
                           reason="Agreed discount")
    s.confirm_document(db, owner, cn)
    for d in (inv, p.receipt, cn, qt, draft):
        pdf = render_pdf(db, d)
        assert pdf[:4] == b"%PDF", d.doc_type
