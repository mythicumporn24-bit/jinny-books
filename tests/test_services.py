import datetime as dt
from decimal import Decimal

import pytest

from app import models as m
from app import services as s

D = Decimal
JAN5 = dt.date(2027, 1, 5)


def make_inv(db, user, client, price=100000, issue=dt.date(2027, 1, 2), confirm_by=None, wht_rate=None):
    inv = s.create_document(db, user, m.INV, client, [("Video production", D(1), D(price))], issue_date=issue,
                            wht_rate=wht_rate)
    if confirm_by:
        s.confirm_document(db, confirm_by, inv)
    return inv


def test_permissions(db, owner, staff, accountant, client):
    inv = make_inv(db, staff, client)
    assert inv.status == "draft"
    with pytest.raises(s.PermissionDenied):
        s.confirm_document(db, staff, inv)
    with pytest.raises(s.PermissionDenied):
        make_inv(db, accountant, client)
    s.confirm_document(db, owner, inv)
    assert inv.status == "issued"
    with pytest.raises(s.BookError):
        s.confirm_document(db, owner, inv)  # not a draft any more


def test_numbering_sequence(db, owner, client):
    a = make_inv(db, owner, client, confirm_by=owner)
    b = make_inv(db, owner, client, confirm_by=owner)
    q = s.create_document(db, owner, m.QT, client, [("x", 1, 10)], issue_date=JAN5)
    s.confirm_document(db, owner, q)
    assert a.number == "INV2570-0001"
    assert b.number == "INV2570-0002"
    assert q.number == "QT2570-0001"


def test_amounts_on_invoice(db, owner, client):
    inv = make_inv(db, owner, client)
    assert inv.vat_amount == D("7000.00") and inv.total == D("107000.00")
    assert inv.wht_amount == D("2000.00") and inv.net_expected == D("105000.00")


def test_full_payment_auto_receipt_and_tawi50(db, owner, client):
    inv = make_inv(db, owner, client, confirm_by=owner)
    p = s.record_payment(db, owner, inv, D("105000"), received_date=JAN5)
    assert p.wht_amount == D("2000.00") and p.wht_rate == D("2")
    rc = db.get(m.Document, p.receipt_id)
    assert rc.status == "issued" and rc.number.startswith("RC2570-")
    assert rc.total == D("107000.00") and rc.vat_amount == D("7000.00")
    assert s.invoice_balance(db, inv) == 0
    assert p.tawi50_status == "pending"
    assert p in s.missing_tawi50(db)
    s.mark_tawi50(db, owner, p, received_date=dt.date(2027, 1, 20))
    assert p.tawi50_status == "received"
    assert p not in s.missing_tawi50(db)


def test_e_wht_one_percent(db, owner, client):
    inv = make_inv(db, owner, client, confirm_by=owner, wht_rate=D("1"))
    p = s.record_payment(db, owner, inv, D("106000"), received_date=JAN5)
    assert p.wht_rate == D("1")
    assert p.tawi50_status == "e_wht_verify"


def test_partial_payment(db, owner, client):
    inv = make_inv(db, owner, client, confirm_by=owner)
    p = s.record_payment(db, owner, inv, D("52500"), received_date=JAN5)
    rc = db.get(m.Document, p.receipt_id)
    assert "Payment for" in rc.lines[0].description
    assert rc.total == D("53500.00")
    assert s.invoice_balance(db, inv) == D("53500.00")


def test_bank_fee(db, owner, client):
    inv = make_inv(db, owner, client, confirm_by=owner)
    p = s.record_payment(db, owner, inv, D("104970"), received_date=JAN5, bank_fee=D("30"))
    assert p.bank_fee == D("30.00")
    assert p.wht_amount == D("2000.00")
    assert s.invoice_balance(db, inv) == 0


def test_overpay_raises(db, owner, client):
    inv = make_inv(db, owner, client, confirm_by=owner)
    with pytest.raises(s.BookError):
        s.record_payment(db, owner, inv, D("200000"), received_date=JAN5, wht_rate=0)


def test_vat_start_requires_reissue(db, owner, client):
    inv = make_inv(db, owner, client, issue=dt.date(2026, 12, 20), confirm_by=owner)
    assert inv.vat_amount == 0
    with pytest.raises(s.BookError, match="vat_started_reissue_invoice"):
        s.record_payment(db, owner, inv, D("98000"), received_date=JAN5)


def test_client_without_tax_id(db, owner):
    c = s.upsert_client(db, owner, "No Tax Id Co")
    inv = make_inv(db, owner, c, confirm_by=owner)
    p = s.record_payment(db, owner, inv, D("105000"), received_date=JAN5)
    rc = db.get(m.Document, p.receipt_id)
    assert rc.status == "draft"
    with pytest.raises(s.BookError, match="client_tax_id_required"):
        s.confirm_document(db, owner, rc)


def test_credit_note(db, owner, client):
    inv = make_inv(db, owner, client, confirm_by=owner)
    with pytest.raises(s.BookError):
        s.create_document(db, owner, m.CN, client, [("disc", 1, 1000)], issue_date=JAN5, ref=inv, reason="x")
    p = s.record_payment(db, owner, inv, D("52500"), received_date=JAN5)
    rc = db.get(m.Document, p.receipt_id)
    with pytest.raises(s.BookError, match="reason"):
        s.create_document(db, owner, m.CN, client, [("disc", 1, 1000)], issue_date=JAN5, ref=rc)
    cn = s.create_document(db, owner, m.CN, client, [("discount", 1, 1000)], issue_date=JAN5, ref=rc,
                           reason="Agreed discount")
    s.confirm_document(db, owner, cn)
    assert cn.total == D("1070.00")
    assert s.credit_total(db, inv) == D("-1070.00")
    assert s.invoice_balance(db, inv) == D("53500.00") - D("1070.00")


def test_void_and_reissue_receipt(db, owner, client):
    inv = make_inv(db, owner, client, confirm_by=owner)
    p = s.record_payment(db, owner, inv, D("105000"), received_date=JAN5)
    rc = db.get(m.Document, p.receipt_id)
    with pytest.raises(s.BookError):
        s.void_document(db, owner, rc, "")
    s.void_document(db, owner, rc, "Wrong address")
    assert rc.status == "void" and p.receipt_id is None
    new = s.reissue_receipt(db, owner, p, replaces=rc)
    assert new.id != rc.id and new.total == D("107000.00")
    assert rc.number in new.notes


def test_month_lock(db, owner, accountant, client):
    c = s.upsert_client(db, owner, "No Tax Id Co")
    inv = make_inv(db, owner, c, confirm_by=owner)
    s.record_payment(db, owner, inv, D("105000"), received_date=JAN5)  # draft RC in January
    with pytest.raises(s.BookError, match="draft_receipts"):
        s.lock_month(db, accountant, 2027, 1)
    s.lock_month(db, accountant, 2027, 2)
    assert s.is_month_locked(db, dt.date(2027, 2, 10))
    with pytest.raises(s.BookError, match="month_locked"):
        s.add_expense(db, owner, dt.date(2027, 2, 10), "Shop", 100)
    with pytest.raises(s.PermissionDenied):
        s.unlock_month(db, accountant, 2027, 2)
    s.unlock_month(db, owner, 2027, 2)
    s.add_expense(db, owner, dt.date(2027, 2, 10), "Shop", 100)


def test_expenses(db, owner, staff):
    e = s.add_expense(db, staff, JAN5, "Camera Rental", 1070, vat_included=True, vendor_tax_id="0000000000002",
                      tax_invoice_no="TI-1")
    assert e.vat_amount == D("70.00") and e.amount_before_vat == D("1000.00")
    assert e.input_vat_claimable
    e2 = s.add_expense(db, staff, JAN5, "Street food", 1070, vat_included=True)
    assert not e2.input_vat_claimable
    e3 = s.add_expense(db, staff, dt.date(2026, 12, 20), "Camera Rental", 1070, vat_included=True,
                       vendor_tax_id="0000000000002", tax_invoice_no="TI-0")
    assert not e3.input_vat_claimable
    e4 = s.add_expense(db, owner, JAN5, "Freelance editor", 10000, wht_rate=3, payee_type="individual")
    assert e4.wht_amount == D("300.00")
    assert e4.wht_cert_no == "WHT2570-0001"


def test_seats(db, owner, staff, accountant):
    s.add_user(db, owner, "Fourth", m.STAFF)
    with pytest.raises(s.BookError, match="no_seats"):
        s.add_user(db, owner, "Fifth", m.STAFF)
    with pytest.raises(s.PermissionDenied):
        s.add_user(db, staff, "X", m.STAFF)


def test_personal_owner_only(db, owner, staff):
    e = s.add_personal(db, owner, JAN5, "income", 5000, category="dividend")
    assert e.amount == D("5000.00")
    with pytest.raises(s.PermissionDenied):
        s.add_personal(db, staff, JAN5, "income", 5000)


def test_link_account(db, staff):
    code = staff.link_code
    assert s.link_account(db, "999999x", "line", "Uabc") is None
    u = s.link_account(db, code, "line", "Uabc", private_chat_id="Uabc")
    assert u.id == staff.id and u.link_code is None
    assert s.user_by_identity(db, "line", "Uabc").id == staff.id
    assert s.user_by_identity(db, "line", "Unknown") is None
