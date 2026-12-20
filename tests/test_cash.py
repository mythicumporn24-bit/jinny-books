"""Deposits / instalments, monthly cash in vs expected, year rundown."""
import datetime as dt
from decimal import Decimal

import pytest

from app import bot, reports
from app import services as svc
from app.channels import line


def _issued_invoice(db, owner, client, amount="100000", issue=dt.date(2027, 1, 10)):
    inv = svc.create_document(db, owner, "INV", client, [("Campaign", Decimal(1), Decimal(amount))], issue_date=issue)
    svc.confirm_document(db, owner, inv)
    return inv


def test_schedule_percent_adds_up(db, owner, client):
    inv = _issued_invoice(db, owner, client, "100001")
    rows = svc.set_schedule(db, owner, inv, [("Deposit", Decimal(30), None, dt.date(2027, 1, 15)),
                                             ("Balance", Decimal(70), None, dt.date(2027, 3, 31))])
    assert sum(r.amount for r in rows) == inv.total
    assert inv.due_date == dt.date(2027, 3, 31)


def test_schedule_mismatch_rejected(db, owner, client):
    inv = _issued_invoice(db, owner, client)
    with pytest.raises(svc.BookError):
        svc.set_schedule(db, owner, inv, [("A", None, Decimal("1000"), dt.date(2027, 1, 15))])


def test_deposit_paid_then_balance_expected(db, owner, client):
    inv = _issued_invoice(db, owner, client)  # 107,000 incl VAT, 2% WHT -> 105,000 cash
    svc.set_schedule(db, owner, inv, [("Deposit", Decimal(50), None, dt.date(2027, 1, 15)),
                                      ("Balance", Decimal(50), None, dt.date(2027, 2, 28))])
    svc.record_payment(db, owner, inv, Decimal("52500"), dt.date(2027, 1, 14), wht_rate=Decimal(2))
    st = svc.schedule_status(db, inv)
    assert st[0]["status"] == "paid" and st[1]["status"] == "due"
    assert st[1]["remaining_cash"] == Decimal("52500.00")
    jan = reports.month_cashflow(db, 2027, 1, dt.date(2027, 1, 20))
    assert jan["received_total"] == Decimal("52500.00") and jan["expected_total"] == 0
    feb = reports.month_cashflow(db, 2027, 2, dt.date(2027, 1, 20))
    assert feb["expected_total"] == Decimal("52500.00")


def test_year_rundown_has_12_months_and_forecast(db, owner, client):
    inv = _issued_invoice(db, owner, client)
    svc.set_schedule(db, owner, inv, [("Deposit", Decimal(50), None, dt.date(2027, 1, 15)),
                                      ("Balance", Decimal(50), None, dt.date(2027, 6, 30))])
    rows = reports.year_rundown(db, 2027, dt.date(2027, 2, 1))
    assert len(rows) == 12
    assert rows[5]["future"] and rows[5]["expected_in"] == Decimal("52500.00")
    assert rows[0]["revenue"] == Decimal("100000.00")


def test_bot_invoice_with_schedule_and_month(db, owner, client):
    line.OUTBOX.clear()
    owner_ident = "Uowner"
    from app import models as m
    db.add(m.Identity(user_id=owner.id, channel="line", external_id=owner_ident, private_chat_id=owner_ident))
    db.flush()
    ctx = bot.Ctx(db, "line", owner_ident, owner_ident, True, owner_ident)
    bot.on_text(ctx, f"/invoice {client.name} | Reels | 100000 | 2% | 50% 15/01/2027, 50% 28/02/2027")
    inv = db.query(m.Document).filter_by(doc_type="INV").one()
    assert len(svc.schedule_status(db, inv)) == 2
    ctx = bot.Ctx(db, "line", owner_ident, owner_ident, True, owner_ident)
    bot.on_text(ctx, "/month")
    assert ctx.out and "this month" in ctx.out[0]["text"].lower()
