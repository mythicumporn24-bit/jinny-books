"""Thai tax rules used by the book.

Rates and dates are settings or constants in one place, so the accountant can check them.
All results are estimates for planning; the accountant files the real returns.
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from .money import ZERO, D, r2

# Personal income tax brackets (upper bound of taxable income, rate %)
PIT_BRACKETS = [
    (Decimal("150000"), Decimal("0")),
    (Decimal("300000"), Decimal("5")),
    (Decimal("500000"), Decimal("10")),
    (Decimal("750000"), Decimal("15")),
    (Decimal("1000000"), Decimal("20")),
    (Decimal("2000000"), Decimal("25")),
    (Decimal("5000000"), Decimal("30")),
    (None, Decimal("35")),
]
PIT_PERSONAL_ALLOWANCE = Decimal("60000")

# Corporate income tax for SMEs (paid-up capital <= 5M and revenue <= 30M)
SME_CIT_BRACKETS = [
    (Decimal("300000"), Decimal("0")),
    (Decimal("3000000"), Decimal("15")),
    (None, Decimal("20")),
]
CIT_STANDARD_RATE = Decimal("20")
SME_MAX_CAPITAL = Decimal("5000000")
SME_MAX_REVENUE = Decimal("30000000")

# Common withholding rates a client deducts from an influencer / service fee
WHT_RATE_HINTS = {
    "advertising": Decimal("2"),
    "service": Decimal("3"),
    "e_withholding": Decimal("1"),  # e-WHT reduced rate, payments 1 Jan 2026 - 31 Dec 2027
}


@dataclass
class Amounts:
    subtotal: Decimal
    vat_rate: Decimal
    vat_amount: Decimal
    total: Decimal
    wht_rate: Decimal
    wht_amount: Decimal
    net_expected: Decimal


def vat_applies(company, on_date: dt.date) -> bool:
    if not company.vat_registered:
        return False
    eff = company.vat_effective_date
    return eff is None or on_date >= eff


def compute_amounts(subtotal, vat_rate, wht_rate) -> Amounts:
    """Fee before VAT -> VAT, total, withholding (on the fee before VAT) and expected cash."""
    subtotal = r2(subtotal)
    vat_rate = D(vat_rate)
    wht_rate = D(wht_rate)
    vat = r2(subtotal * vat_rate / 100)
    total = subtotal + vat
    wht = r2(subtotal * wht_rate / 100)
    return Amounts(subtotal, vat_rate, vat, total, wht_rate, wht, total - wht)


def split_vat_inclusive(total, vat_rate) -> tuple[Decimal, Decimal]:
    """A VAT-inclusive total -> (before VAT, VAT)."""
    total = r2(total)
    base = r2(total * 100 / (100 + D(vat_rate)))
    return base, total - base


def guess_wht_from_cash(subtotal, total, cash_received) -> tuple[Decimal, Decimal]:
    """What the client withheld, given the cash that arrived. Returns (wht_amount, rate%)."""
    wht = r2(D(total) - D(cash_received))
    if wht <= 0 or D(subtotal) <= 0:
        return ZERO, ZERO
    rate = r2(wht / D(subtotal) * 100)
    for candidate in (Decimal("1"), Decimal("1.5"), Decimal("2"), Decimal("3"), Decimal("5")):
        if abs(rate - candidate) <= Decimal("0.05"):
            rate = candidate
            break
    return wht, rate


def _progressive(amount: Decimal, brackets) -> Decimal:
    tax = ZERO
    lower = ZERO
    for upper, rate in brackets:
        if amount <= lower:
            break
        top = amount if upper is None else min(amount, upper)
        tax += (top - lower) * rate / 100
        if upper is None or amount <= upper:
            break
        lower = upper
    return r2(tax)


def corporate_income_tax(net_profit, revenue, paid_up_capital) -> tuple[Decimal, bool]:
    net_profit = D(net_profit)
    if net_profit <= 0:
        return ZERO, True
    sme = D(paid_up_capital) <= SME_MAX_CAPITAL and D(revenue) <= SME_MAX_REVENUE
    if sme:
        return _progressive(net_profit, SME_CIT_BRACKETS), True
    return r2(net_profit * CIT_STANDARD_RATE / 100), False


def personal_income_tax(income, expenses, extra_allowances=ZERO) -> Decimal:
    taxable = D(income) - D(expenses) - PIT_PERSONAL_ALLOWANCE - D(extra_allowances)
    if taxable <= 0:
        return ZERO
    return _progressive(taxable, PIT_BRACKETS)


# ---------------------------------------------------------------------------
# Filing calendar
@dataclass
class Deadline:
    form: str
    label_th: str
    label_en: str
    period: str
    paper_due: dt.date
    efile_due: dt.date


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _safe_date(year: int, month: int, day: int) -> dt.date:
    return dt.date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _efile(paper: dt.date, extension_until: dt.date | None) -> dt.date:
    """Online filing gets 8 extra days while the decree is in force."""
    if extension_until and paper <= extension_until:
        return paper + dt.timedelta(days=8)
    return paper


def monthly_deadlines(year: int, month: int, vat_registered: bool, has_wht: bool, has_payroll: bool = False,
                      foreign_services: bool = False, extension_until: dt.date | None = None) -> list[Deadline]:
    """Returns for transactions in (year, month)."""
    ny, nm = _next_month(year, month)
    period = f"{month:02d}/{year}"
    out = []
    if vat_registered:
        paper = _safe_date(ny, nm, 15)
        out.append(Deadline("PP30", "ภ.พ.30 ภาษีมูลค่าเพิ่ม", "PP.30 VAT return", period, paper, _efile(paper, extension_until)))
    if has_wht:
        paper = _safe_date(ny, nm, 7)
        out.append(Deadline("PND3/53", "ภ.ง.ด.3 / ภ.ง.ด.53 ภาษีหัก ณ ที่จ่าย", "PND.3 / PND.53 withholding tax",
                            period, paper, _efile(paper, extension_until)))
    if foreign_services:
        paper = _safe_date(ny, nm, 7)
        out.append(Deadline("PP36/PND54", "ภ.พ.36 / ภ.ง.ด.54 บริการจากต่างประเทศ", "PP.36 / PND.54 foreign services",
                            period, paper, _efile(paper, extension_until)))
    if has_payroll:
        paper = _safe_date(ny, nm, 7)
        out.append(Deadline("PND1", "ภ.ง.ด.1 ภาษีเงินเดือน", "PND.1 salary withholding", period, paper,
                            _efile(paper, extension_until)))
        sso = _safe_date(ny, nm, 15)
        out.append(Deadline("SSO", "เงินสมทบประกันสังคม (สปส.1-10)", "Social security contribution", period, sso, sso))
    return out


def annual_deadlines(fiscal_year: int, entity_type: str, extension_until: dt.date | None = None,
                     has_payroll: bool = False) -> list[Deadline]:
    """Calendar fiscal year assumed."""
    year_end = dt.date(fiscal_year, 12, 31)
    if entity_type == "company":
        pnd51 = dt.date(fiscal_year, 8, 31)
        pnd50 = year_end + dt.timedelta(days=150)
        agm = dt.date(fiscal_year + 1, 4, 30)
        out = [
            Deadline("PND51", "ภ.ง.ด.51 ภาษีเงินได้นิติบุคคลครึ่งปี", "PND.51 half-year corporate tax",
                     f"H1/{fiscal_year}", pnd51, _efile(pnd51, extension_until)),
            Deadline("AGM", "ประชุมผู้ถือหุ้นอนุมัติงบการเงิน (ภายใน 4 เดือน)", "Shareholders' meeting approves accounts",
                     str(fiscal_year), agm, agm),
            Deadline("DBD", "ส่งงบการเงิน DBD e-Filing (ภายใน 1 เดือนหลังประชุม)", "File financial statements with DBD",
                     str(fiscal_year), dt.date(fiscal_year + 1, 5, 31), dt.date(fiscal_year + 1, 5, 31)),
            Deadline("PND50", "ภ.ง.ด.50 ภาษีเงินได้นิติบุคคลประจำปี", "PND.50 annual corporate tax",
                     str(fiscal_year), pnd50, _efile(pnd50, extension_until)),
        ]
        if has_payroll:
            out.append(Deadline("PND1K", "ภ.ง.ด.1ก สรุปเงินเดือนทั้งปี", "PND.1 Kor annual salary summary",
                                str(fiscal_year), dt.date(fiscal_year + 1, 2, 28), dt.date(fiscal_year + 1, 2, 28)))
        return out
    return [
        Deadline("PND94", "ภ.ง.ด.94 ภาษีเงินได้บุคคลธรรมดาครึ่งปี", "PND.94 half-year personal tax",
                 f"H1/{fiscal_year}", dt.date(fiscal_year, 9, 30), _efile(dt.date(fiscal_year, 9, 30), extension_until)),
        Deadline("PND90", "ภ.ง.ด.90 ภาษีเงินได้บุคคลธรรมดาประจำปี", "PND.90 annual personal tax",
                 str(fiscal_year), dt.date(fiscal_year + 1, 3, 31), _efile(dt.date(fiscal_year + 1, 3, 31), extension_until)),
    ]


def upcoming_deadlines(today: dt.date, company, has_wht: bool, days: int = 45) -> list[Deadline]:
    out: list[Deadline] = []
    y, m = today.year, today.month
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    ext = getattr(company, "efile_extension_until", None)
    payroll = bool(getattr(company, "has_payroll", False))
    foreign = bool(getattr(company, "pays_foreign_services", False))

    def vat_on(yy, mm):
        return company.vat_registered and (company.vat_effective_date is None
                                           or company.vat_effective_date <= _safe_date(yy, mm, 28))
    out += monthly_deadlines(py, pm, vat_on(py, pm), has_wht, payroll, foreign and vat_on(py, pm), ext)
    out += monthly_deadlines(y, m, vat_on(y, m), has_wht, payroll, foreign and vat_on(y, m), ext)
    out += annual_deadlines(y, company.entity_type, ext, payroll) + annual_deadlines(y - 1, company.entity_type, ext, payroll)
    horizon = today + dt.timedelta(days=days)
    out = [d for d in out if today <= d.efile_due <= horizon]
    return sorted(out, key=lambda d: d.efile_due)
