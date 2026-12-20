import datetime as dt
from decimal import Decimal

import pytest

from app import money, tax


@pytest.mark.parametrize("amount,expected", [
    (0, "ศูนย์บาทถ้วน"),
    (1, "หนึ่งบาทถ้วน"),
    (11, "สิบเอ็ดบาทถ้วน"),
    (21, "ยี่สิบเอ็ดบาทถ้วน"),
    (101, "หนึ่งร้อยเอ็ดบาทถ้วน"),
    (1001, "หนึ่งพันเอ็ดบาทถ้วน"),
    (1000001, "หนึ่งล้านเอ็ดบาทถ้วน"),
    (107000, "หนึ่งแสนเจ็ดพันบาทถ้วน"),
    (Decimal("1234.50"), "หนึ่งพันสองร้อยสามสิบสี่บาทห้าสิบสตางค์"),
    (Decimal("0.25"), "ยี่สิบห้าสตางค์"),
])
def test_bahttext(amount, expected):
    assert money.bahttext(amount) == expected


def test_english_words():
    assert money.english_number_words(107000).lower().startswith("one hundred seven thousand")
    assert "baht" in money.english_baht_words(Decimal("1234.50")).lower()


def test_thai_date_and_parse():
    assert "2570" in money.thai_date(dt.date(2027, 1, 5))
    assert money.parse_date("05/01/2570") == dt.date(2027, 1, 5)
    assert money.parse_date("2027-01-05") == dt.date(2027, 1, 5)


def test_compute_amounts():
    a = tax.compute_amounts(Decimal("100000"), Decimal("7"), Decimal("2"))
    assert a.vat_amount == Decimal("7000.00")
    assert a.total == Decimal("107000.00")
    assert a.wht_amount == Decimal("2000.00")
    assert a.net_expected == Decimal("105000.00")


def test_guess_wht_from_cash():
    wht, rate = tax.guess_wht_from_cash(Decimal("100000"), Decimal("107000"), Decimal("105000"))
    assert wht == Decimal("2000.00") and rate == Decimal("2")
    wht, rate = tax.guess_wht_from_cash(Decimal("100000"), Decimal("107000"), Decimal("107000"))
    assert wht == 0


def test_corporate_income_tax_sme():
    cit = lambda p: tax.corporate_income_tax(Decimal(p), Decimal("10000000"), Decimal("1000000"))[0]  # noqa: E731
    assert cit(300000) == 0
    assert cit(1000000) == Decimal("105000")
    assert cit(5000000) == Decimal("405000") + Decimal("400000")


def test_personal_income_tax_zero_for_small_income():
    assert tax.personal_income_tax(Decimal("100000"), Decimal("50000")) == 0
    assert tax.personal_income_tax(Decimal("2000000"), Decimal("0")) > 0


def _find(deadlines, code):
    for d in deadlines:
        if code in (d.form):
            return d
    raise AssertionError(f"{code} not in {deadlines}")


def test_monthly_deadlines_efile_extension():
    dec = tax.monthly_deadlines(2026, 12, True, True, extension_until=dt.date(2027, 1, 31))
    pp30 = _find(dec, "PP30")
    assert pp30.paper_due == dt.date(2027, 1, 15)
    assert pp30.efile_due == dt.date(2027, 1, 23)
    feb = tax.monthly_deadlines(2027, 2, True, True, extension_until=dt.date(2027, 1, 31))
    pp30 = _find(feb, "PP30")
    assert pp30.paper_due == dt.date(2027, 3, 15) == pp30.efile_due


def test_pnd50_150_days():
    ds = tax.annual_deadlines(2027, "company")
    pnd50 = _find(ds, "PND50")
    assert pnd50.paper_due == dt.date(2027, 12, 31) + dt.timedelta(days=150)
