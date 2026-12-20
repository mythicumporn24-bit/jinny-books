"""Summaries, tax estimates and the reports sent to LINE and to the accountant."""
from __future__ import annotations

import calendar
import datetime as dt
import io
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from . import services as svc
from .i18n import t
from .money import ZERO, fmt, month_name, r2
from .tax import corporate_income_tax, personal_income_tax, upcoming_deadlines


def month_range(year: int, month: int) -> tuple[dt.date, dt.date]:
    return dt.date(year, month, 1), dt.date(year, month, calendar.monthrange(year, month)[1])


def _issued(db: Session, types, start, end):
    return db.scalars(select(m.Document).where(m.Document.doc_type.in_(types), m.Document.status == "issued",
                                               m.Document.issue_date >= start, m.Document.issue_date <= end)
                      .order_by(m.Document.issue_date, m.Document.number)).all()


def expense_cost(e: m.Expense) -> Decimal:
    """Cost for profit: VAT you can claim back is not a cost."""
    return e.amount_before_vat if e.input_vat_claimable else e.total


@dataclass
class Summary:
    start: dt.date
    end: dt.date
    billed: Decimal = ZERO            # invoices issued (before VAT), after credit/debit notes
    received_base: Decimal = ZERO     # receipts issued (before VAT)
    cash_in: Decimal = ZERO           # money that hit the bank from clients
    other_income: Decimal = ZERO
    expenses: Decimal = ZERO          # cost basis
    expenses_total_paid: Decimal = ZERO
    output_vat: Decimal = ZERO
    input_vat: Decimal = ZERO
    wht_credit: Decimal = ZERO        # withheld by clients (your tax credit)
    wht_to_remit_pnd3: Decimal = ZERO
    wht_to_remit_pnd53: Decimal = ZERO
    by_category: dict = field(default_factory=dict)
    by_client: dict = field(default_factory=dict)

    @property
    def revenue(self) -> Decimal:
        return self.billed + self.other_income

    @property
    def profit(self) -> Decimal:
        return self.revenue - self.expenses

    @property
    def vat_payable(self) -> Decimal:
        return self.output_vat - self.input_vat

    @property
    def margin(self) -> Decimal:
        return r2(self.profit / self.revenue * 100) if self.revenue else ZERO


def summarize(db: Session, start: dt.date, end: dt.date) -> Summary:
    s = Summary(start, end)
    for d in _issued(db, [m.INV, m.CN, m.DN], start, end):
        if d.doc_type == m.INV:
            s.billed += d.subtotal
            s.by_client[d.client.name] = s.by_client.get(d.client.name, ZERO) + d.subtotal
        elif d.doc_type == m.CN:
            s.billed -= d.subtotal
            s.output_vat -= d.vat_amount
            s.by_client[d.client.name] = s.by_client.get(d.client.name, ZERO) - d.subtotal
        else:
            s.billed += d.subtotal
            s.output_vat += d.vat_amount
            s.by_client[d.client.name] = s.by_client.get(d.client.name, ZERO) + d.subtotal
    for d in _issued(db, [m.RC], start, end):
        s.received_base += d.subtotal
        s.output_vat += d.vat_amount
        if d.ref_document_id is None:  # cash sale with no invoice
            s.billed += d.subtotal
            s.by_client[d.client.name] = s.by_client.get(d.client.name, ZERO) + d.subtotal
    for p in db.scalars(select(m.Payment).where(m.Payment.received_date >= start, m.Payment.received_date <= end)):
        s.cash_in += p.amount_received
        s.wht_credit += p.wht_amount
    for oi in db.scalars(select(m.OtherIncome).where(m.OtherIncome.income_date >= start,
                                                     m.OtherIncome.income_date <= end)):
        s.other_income += oi.amount
        s.output_vat += oi.vat_amount
        s.cash_in += oi.amount + oi.vat_amount - oi.wht_amount
        s.wht_credit += oi.wht_amount
    for e in db.scalars(select(m.Expense).where(m.Expense.expense_date >= start, m.Expense.expense_date <= end)):
        cost = expense_cost(e)
        s.expenses += cost
        s.expenses_total_paid += e.total - e.wht_amount
        s.by_category[e.category] = s.by_category.get(e.category, ZERO) + cost
        if e.input_vat_claimable:
            s.input_vat += e.vat_amount
    # Withholding belongs to the month it is paid
    for e in db.scalars(select(m.Expense).where(m.Expense.paid.is_(True), m.Expense.wht_amount > 0,
                                                m.Expense.paid_date >= start, m.Expense.paid_date <= end)):
        if e.payee_type == "individual":
            s.wht_to_remit_pnd3 += e.wht_amount
        else:
            s.wht_to_remit_pnd53 += e.wht_amount
    # Barter / gifted products are income at market value once the job is done
    for j in db.scalars(select(m.Job).where(m.Job.is_barter.is_(True), m.Job.status == "done",
                                            m.Job.posting_date >= start, m.Job.posting_date <= end)):
        s.other_income += j.barter_value
    return s


def monthly_series(db: Session, year: int) -> list[tuple[int, Summary]]:
    return [(mo, summarize(db, *month_range(year, mo))) for mo in range(1, 13)]


def aging(db: Session, today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    out = []
    for inv, bal in svc.open_invoices(db):
        due = inv.due_date or inv.issue_date
        days = (today - due).days
        bucket = "current" if days <= 0 else "1-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
        out.append({"invoice": inv, "balance": bal, "days_overdue": max(days, 0), "bucket": bucket})
    return out


@dataclass
class TaxEstimate:
    year: int
    months_elapsed: int
    revenue_ytd: Decimal
    profit_ytd: Decimal
    projected_revenue: Decimal
    projected_profit: Decimal
    income_tax_projected: Decimal
    income_tax_on_ytd: Decimal
    wht_credit_ytd: Decimal
    is_sme: bool
    entity_type: str
    half_year_estimate: Decimal  # PND.51 / PND.94 guide

    @property
    def balance_after_credits(self) -> Decimal:
        return self.income_tax_projected - self.wht_credit_ytd


def tax_estimate(db: Session, year: int, today: dt.date | None = None) -> TaxEstimate:
    today = today or dt.date.today()
    company = svc.get_company(db)
    if year < today.year:
        months = 12
        end = dt.date(year, 12, 31)
    elif year > today.year:
        months = 0
        end = dt.date(year, 1, 1) - dt.timedelta(days=1)
    else:
        months = today.month
        end = today
    s = summarize(db, dt.date(year, 1, 1), end)
    factor = Decimal(12) / Decimal(months) if months else Decimal(0)
    proj_rev = r2(s.revenue * factor)
    proj_profit = r2(s.profit * factor)
    if company.entity_type == "company":
        tax_proj, sme = corporate_income_tax(proj_profit, proj_rev, company.paid_up_capital)
        tax_ytd, _ = corporate_income_tax(s.profit, s.revenue, company.paid_up_capital)
        half, _ = corporate_income_tax(proj_profit / 2, proj_rev, company.paid_up_capital)
    else:
        sme = False
        tax_proj = personal_income_tax(proj_rev, proj_rev - proj_profit)
        tax_ytd = personal_income_tax(s.revenue, s.revenue - s.profit)
        h1 = summarize(db, dt.date(year, 1, 1), dt.date(year, 6, 30))
        half = personal_income_tax(h1.revenue, h1.revenue - h1.profit)
    return TaxEstimate(year, months, s.revenue, s.profit, proj_rev, proj_profit, tax_proj, tax_ytd, s.wht_credit, sme,
                       company.entity_type, half)


# ---------------------------------------------------------------------------
# Rows for the accountant
def sales_tax_rows(db: Session, year: int, month: int) -> list[dict]:
    start, end = month_range(year, month)
    rows = []
    docs = db.scalars(select(m.Document).where(m.Document.doc_type.in_([m.RC, m.CN, m.DN]),
                                               m.Document.status.in_(["issued", "void"]),
                                               m.Document.issue_date >= start, m.Document.issue_date <= end)
                      .order_by(m.Document.issue_date, m.Document.number)).all()
    for d in docs:
        sign = Decimal(-1) if d.doc_type == m.CN else Decimal(1)
        if d.status == "void":  # keep the number in the report so there are no gaps
            sign = ZERO
        rows.append({"date": d.issue_date, "number": d.number, "type": d.doc_type,
                     "client": d.client.name + (" (ยกเลิก / void)" if d.status == "void" else ""),
                     "tax_id": d.client.tax_id, "branch": d.client.branch, "base": sign * d.subtotal,
                     "vat": sign * d.vat_amount, "total": sign * d.total})
    for oi in db.scalars(select(m.OtherIncome).where(m.OtherIncome.income_date >= start, m.OtherIncome.income_date <= end,
                                                     m.OtherIncome.vat_treatment.in_(["7", "0"]))):
        rows.append({"date": oi.income_date, "number": f"OI-{oi.id}", "type": f"VAT {oi.vat_treatment}%",
                     "client": oi.source, "tax_id": "", "branch": "", "base": oi.amount, "vat": oi.vat_amount,
                     "total": oi.amount + oi.vat_amount})
    return sorted(rows, key=lambda r: (r["date"], r["number"] or ""))


def purchase_tax_rows(db: Session, year: int, month: int) -> list[dict]:
    start, end = month_range(year, month)
    rows = []
    for e in db.scalars(select(m.Expense).where(m.Expense.expense_date >= start, m.Expense.expense_date <= end,
                                                m.Expense.input_vat_claimable.is_(True))
                        .order_by(m.Expense.expense_date)):
        rows.append({"date": e.expense_date, "number": e.tax_invoice_no, "vendor": e.vendor,
                     "tax_id": e.vendor_tax_id, "branch": e.vendor_branch, "base": e.amount_before_vat,
                     "vat": e.vat_amount, "total": e.total})
    return rows


def wht_payable_rows(db: Session, year: int, month: int) -> list[m.Expense]:
    start, end = month_range(year, month)
    return list(db.scalars(select(m.Expense).where(m.Expense.paid_date >= start, m.Expense.paid_date <= end,
                                                   m.Expense.paid.is_(True), m.Expense.wht_amount > 0)
                           .order_by(m.Expense.paid_date)))


def pnd_attachment_csv(db: Session, year: int, month: int, payee_type: str) -> str:
    """ใบแนบ ภ.ง.ด.3 (individual) / ภ.ง.ด.53 (company) as CSV for the accountant to key or import."""
    import csv
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ลำดับ", "เลขประจำตัวผู้เสียภาษี", "สาขา", "ชื่อผู้มีเงินได้", "ที่อยู่", "วันที่จ่าย", "ประเภทเงินได้",
                "อัตราภาษี %", "จำนวนเงินที่จ่าย", "ภาษีที่หัก", "เงื่อนไข", "เลขที่ 50 ทวิ"])
    i = 0
    for e in wht_payable_rows(db, year, month):
        if e.payee_type != payee_type:
            continue
        i += 1
        w.writerow([i, e.vendor_tax_id, e.vendor_branch or ("" if payee_type == "individual" else "00000"), e.vendor,
                    e.payee_address, f"{e.paid_date:%d/%m}/{e.paid_date.year + 543}", e.income_type,
                    f"{e.wht_rate:g}", f"{e.amount_before_vat:.2f}", f"{e.wht_amount:.2f}", e.wht_condition,
                    e.wht_cert_no])
    return buf.getvalue()


def export_month_xlsx(db: Session, year: int, month: int) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    bold = Font(bold=True)

    def sheet(title, header, rows):
        ws = wb.create_sheet(title)
        ws.append(header)
        for c in ws[1]:
            c.font = bold
        for r in rows:
            ws.append(r)
        for col in ws.columns:
            width = max(len(str(c.value or "")) for c in col) + 2
            ws.column_dimensions[col[0].column_letter].width = min(width, 50)
        return ws

    start, end = month_range(year, month)
    s = summarize(db, start, end)
    ws = wb.active
    ws.title = "Summary"
    for label, val in [("Period", f"{year}-{month:02d}"), ("Billed (before VAT)", s.billed),
                       ("Receipts issued (before VAT)", s.received_base), ("Other income", s.other_income),
                       ("Expenses (cost)", s.expenses), ("Profit", s.profit), ("Output VAT", s.output_vat),
                       ("Input VAT (claimable)", s.input_vat), ("VAT payable (PP.30)", s.vat_payable),
                       ("WHT withheld by clients", s.wht_credit), ("WHT to remit PND.3", s.wht_to_remit_pnd3),
                       ("WHT to remit PND.53", s.wht_to_remit_pnd53)]:
        ws.append([label, float(val) if isinstance(val, Decimal) else val])
    ws.column_dimensions["A"].width = 34
    company = svc.get_company(db)

    def vat_header(ws, title):
        ws.insert_rows(1, 5)
        ws["A1"] = title
        ws["A1"].font = Font(bold=True, size=13)
        ws["A2"] = f"เดือนภาษี {month_name(month, 'th')} ปี {year + 543}"
        ws["A3"] = f"ชื่อผู้ประกอบการ {company.name_th}"
        ws["A4"] = f"เลขประจำตัวผู้เสียภาษีอากร {company.tax_id}   " + (
            "สำนักงานใหญ่" if company.branch in ("", "00000") else f"สาขาที่ {company.branch}")

    ws_s = sheet("รายงานภาษีขาย", ["ลำดับ", "วันที่", "เลขที่", "ประเภท", "ชื่อผู้ซื้อ", "เลขผู้เสียภาษี", "สาขา",
                                   "มูลค่าสินค้าหรือบริการ", "จำนวนเงินภาษีมูลค่าเพิ่ม", "รวม"],
                 [[i + 1, r["date"], r["number"], r["type"], r["client"], r["tax_id"], r["branch"], float(r["base"]),
                   float(r["vat"]), float(r["total"])] for i, r in enumerate(sales_tax_rows(db, year, month))])
    vat_header(ws_s, "รายงานภาษีขาย")
    ws_p = sheet("รายงานภาษีซื้อ", ["ลำดับ", "วันที่", "เลขที่ใบกำกับ", "ชื่อผู้ขาย", "เลขผู้เสียภาษี", "สาขา",
                                    "มูลค่าสินค้าหรือบริการ", "จำนวนเงินภาษีมูลค่าเพิ่ม", "รวม"],
                 [[i + 1, r["date"], r["number"], r["vendor"], r["tax_id"], r["branch"], float(r["base"]),
                   float(r["vat"]), float(r["total"])] for i, r in enumerate(purchase_tax_rows(db, year, month))])
    vat_header(ws_p, "รายงานภาษีซื้อ")
    sheet("ภงด3-53", ["Paid date", "Payee", "Tax ID", "Type", "Income type", "Before VAT", "WHT %", "WHT", "50 ทวิ no."],
          [[e.paid_date, e.vendor, e.vendor_tax_id, "PND3" if e.payee_type == "individual" else "PND53", e.income_type,
            float(e.amount_before_vat), float(e.wht_rate), float(e.wht_amount), e.wht_cert_no]
           for e in wht_payable_rows(db, year, month)])
    sheet("ภพ36 foreign services", ["Date", "Vendor", "Amount", "VAT 7% to self-assess"],
          [[e.expense_date, e.vendor, float(e.total), float(r2(e.total * company.vat_rate / 100))]
           for e in db.scalars(select(m.Expense).where(m.Expense.is_foreign_service.is_(True),
                                                        m.Expense.expense_date >= start, m.Expense.expense_date <= end))])
    sheet("Invoices", ["Date", "Number", "Client", "Before VAT", "VAT", "Total", "Status", "Balance"],
          [[d.issue_date, d.number, d.client.name, float(d.subtotal), float(d.vat_amount), float(d.total), d.status,
            float(svc.invoice_balance(db, d))] for d in db.scalars(
              select(m.Document).where(m.Document.doc_type == m.INV, m.Document.number.is_not(None),
                                       m.Document.issue_date >= start, m.Document.issue_date <= end))])
    sheet("Payments", ["Date", "Client", "Invoice", "Cash", "WHT", "WHT %", "50 ทวิ"],
          [[p.received_date, p.client.name, p.invoice.number if p.invoice else "", float(p.amount_received),
            float(p.wht_amount), float(p.wht_rate), p.tawi50_status] for p in db.scalars(
              select(m.Payment).where(m.Payment.received_date >= start, m.Payment.received_date <= end))])
    sheet("Expenses", ["Date", "Vendor", "Tax ID", "Tax invoice no.", "Category", "Before VAT", "VAT", "Total",
                       "Input VAT claimable", "WHT", "Payee", "Reviewed", "Note"],
          [[e.expense_date, e.vendor, e.vendor_tax_id, e.tax_invoice_no, e.category, float(e.amount_before_vat),
            float(e.vat_amount), float(e.total), "yes" if e.input_vat_claimable else "no", float(e.wht_amount),
            e.payee_type, "yes" if e.reviewed else "no", e.accountant_note] for e in db.scalars(
              select(m.Expense).where(m.Expense.expense_date >= start, m.Expense.expense_date <= end))])
    sheet("Other income", ["Date", "Source", "Description", "THB", "Currency", "Original", "WHT"],
          [[o.income_date, o.source, o.description, float(o.amount), o.currency,
            float(o.original_amount) if o.original_amount is not None else None, float(o.wht_amount)]
           for o in db.scalars(select(m.OtherIncome).where(m.OtherIncome.income_date >= start,
                                                           m.OtherIncome.income_date <= end))])
    sheet("50 ทวิ missing", ["Payment date", "Client", "Tax ID", "Invoice", "WHT"],
          [[p.received_date, p.client.name, p.client.tax_id, p.invoice.number if p.invoice else "",
            float(p.wht_amount)] for p in svc.missing_tawi50(db)])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# LINE report texts
def _period_label(start: dt.date, end: dt.date, lang: str) -> str:
    return f"{start:%d/%m} - {end:%d/%m/%Y}" if lang == "en" else f"{start:%d/%m} - {end.day:02d}/{end.month:02d}/{end.year + 543}"


def owner_weekly_report(db: Session, lang: str, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    company = svc.get_company(db)
    week_start = today - dt.timedelta(days=7)
    wk = summarize(db, week_start, today - dt.timedelta(days=1))
    mtd = summarize(db, today.replace(day=1), today)
    ytd = summarize(db, dt.date(today.year, 1, 1), today)
    est = tax_estimate(db, today.year, today)
    ag = aging(db, today)
    overdue = [a for a in ag if a["days_overdue"] > 0]
    missing = svc.missing_tawi50(db)
    drafts = db.scalars(select(m.Document).where(m.Document.status == "draft")).all()
    unreviewed = db.scalars(select(m.Expense).where(m.Expense.reviewed.is_(False))).all()
    L = []
    L.append(t("rep_owner_title", lang))
    L.append(_period_label(week_start, today - dt.timedelta(days=1), lang))
    L.append("")
    L.append(t("rep_last_week", lang))
    L.append(f"• {t('cash_in', lang)}: {fmt(wk.cash_in)}")
    L.append(f"• {t('billed', lang)}: {fmt(wk.billed)}")
    L.append(f"• {t('expenses', lang)}: {fmt(wk.expenses)}")
    L.append("")
    L.append(f"{t('rep_month_to_date', lang)} ({month_name(today.month, lang)})")
    L.append(f"• {t('revenue', lang)}: {fmt(mtd.revenue)}")
    L.append(f"• {t('expenses', lang)}: {fmt(mtd.expenses)}")
    L.append(f"• {t('profit', lang)}: {fmt(mtd.profit)}")
    if company.vat_registered:
        L.append(f"• {t('vat_payable', lang)}: {fmt(mtd.vat_payable)}")
    L.append("")
    L.append(f"{t('rep_year_to_date', lang)} {today.year if lang == 'en' else today.year + 543}")
    L.append(f"• {t('revenue', lang)}: {fmt(ytd.revenue)}")
    L.append(f"• {t('profit', lang)}: {fmt(ytd.profit)} ({ytd.margin}%)")
    L.append(f"• {t('income_tax_projected', lang)}: {fmt(est.income_tax_projected)}")
    L.append(f"• {t('wht_credit', lang)}: {fmt(est.wht_credit_ytd)}")
    L.append("")
    cf = month_cashflow(db, today.year, today.month, today)
    L.append(f"{t('cash_this_month', lang)}: {fmt(cf['received_total'])}")
    L.append(f"{t('still_expected_this_month', lang)}: {fmt(cf['expected_total'])}")
    for r in cf["expected"][:8]:
        L.append(f"• {r['due_date']:%d/%m} {r['client'].name} {r['label']} {fmt(r['remaining_cash'])}"
                 + (" ⚠️" if r["due_date"] < today else ""))
    L.append("")
    total_owed = sum((a["balance"] for a in ag), ZERO)
    L.append(f"{t('receivables', lang)}: {fmt(total_owed)} ({len(ag)})")
    for a in overdue[:8]:
        inv = a["invoice"]
        L.append(f"• {inv.client.name} {inv.number} {fmt(a['balance'])} — {a['days_overdue']} {t('days_late', lang)}")
    L.append("")
    L.append(f"{t('missing_50', lang)}: {len(missing)}")
    for p in missing[:8]:
        L.append(f"• {p.client.name} {fmt(p.wht_amount)} ({p.invoice.number if p.invoice else ''})")
    if drafts:
        L.append("")
        L.append(f"{t('drafts_waiting', lang)}: {len(drafts)}")
    if unreviewed:
        L.append(f"{t('expenses_unreviewed', lang)}: {len(unreviewed)}")
    dl = upcoming_deadlines(today, company, has_wht=True, days=21)
    if dl:
        L.append("")
        L.append(t("deadlines", lang))
        for d in dl:
            L.append(f"• {d.label_th if lang == 'th' else d.label_en} {d.period}: {d.efile_due:%d/%m}")
    L.append("")
    L.append(t("estimate_note", lang))
    return "\n".join(L)


def accountant_weekly_report(db: Session, lang: str, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    company = svc.get_company(db)
    py, pm = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    prev = summarize(db, *month_range(py, pm))
    cur = summarize(db, today.replace(day=1), today)
    unreviewed = db.scalars(select(m.Expense).where(m.Expense.reviewed.is_(False))).all()
    no_tax_inv = db.scalars(select(m.Expense).where(m.Expense.vat_amount > 0,
                                                    m.Expense.input_vat_claimable.is_(False))).all()
    missing = svc.missing_tawi50(db)
    locked_prev = svc.is_month_locked(db, dt.date(py, pm, 1))
    L = [t("rep_acct_title", lang), ""]
    for label, s, y, mo in ((t("last_month", lang), prev, py, pm), (t("this_month", lang), cur, today.year, today.month)):
        L.append(f"{label}: {month_name(mo, lang)} {y if lang == 'en' else y + 543}")
        if company.vat_registered:
            L.append(f"• {t('output_vat', lang)}: {fmt(s.output_vat)}")
            L.append(f"• {t('input_vat', lang)}: {fmt(s.input_vat)}")
            L.append(f"• {t('vat_payable', lang)}: {fmt(s.vat_payable)}")
        L.append(f"• {t('wht_to_remit', lang)} PND.3: {fmt(s.wht_to_remit_pnd3)} / PND.53: {fmt(s.wht_to_remit_pnd53)}")
        L.append(f"• {t('revenue', lang)}: {fmt(s.revenue)} / {t('expenses', lang)}: {fmt(s.expenses)}")
        L.append("")
    draft_rc = db.scalars(select(m.Document).where(m.Document.doc_type == m.RC, m.Document.status == "draft")).all()
    L.append(f"{t('month_locked', lang) if locked_prev else t('month_not_locked', lang)}")
    if draft_rc:
        L.append(f"⚠️ {t('draft_receipts', lang)}: {len(draft_rc)}")
    L.append(f"{t('expenses_unreviewed', lang)}: {len(unreviewed)}")
    L.append(f"{t('vat_without_tax_invoice', lang)}: {len(no_tax_inv)}")
    L.append(f"{t('missing_50', lang)}: {len(missing)}")
    dl = upcoming_deadlines(today, company, has_wht=True, days=30)
    if dl:
        L.append("")
        L.append(t("deadlines", lang))
        for d in dl:
            L.append(f"• {d.label_th if lang == 'th' else d.label_en} {d.period}: {d.efile_due:%d/%m}")
    from .config import settings
    L.append("")
    L.append(f"{t('export_link', lang)}: {settings.base_url}/reports")
    return "\n".join(L)


def staff_weekly_report(db: Session, lang: str, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    ag = aging(db, today)
    missing = svc.missing_tawi50(db)
    soon = today + dt.timedelta(days=14)
    jobs = db.scalars(select(m.Job).where(m.Job.posting_date >= today, m.Job.posting_date <= soon,
                                          m.Job.status.in_(["confirmed", "lead"])).order_by(m.Job.posting_date)).all()
    drafts = db.scalars(select(m.Document).where(m.Document.status == "draft")).all()
    L = [t("rep_staff_title", lang), ""]
    L.append(t("posting_soon", lang))
    for j in jobs:
        L.append(f"• {j.posting_date:%d/%m} {j.client.name}: {j.title}")
    if not jobs:
        L.append("• -")
    L.append("")
    L.append(t("to_chase_payment", lang))
    for a in [a for a in ag if a["days_overdue"] > 0][:10]:
        inv = a["invoice"]
        L.append(f"• {inv.client.name} {inv.number} {fmt(a['balance'])} ({a['days_overdue']} {t('days_late', lang)})")
    L.append("")
    L.append(t("to_chase_50", lang))
    for p in missing[:15]:
        L.append(f"• {p.client.name} — {p.invoice.number if p.invoice else ''} {fmt(p.wht_amount)}")
    if not missing:
        L.append("• -")
    if drafts:
        L.append("")
        L.append(f"{t('drafts_waiting', lang)}: {len(drafts)}")
    return "\n".join(L)


def tawi50_request_text(p: m.Payment, company: m.Company) -> str:
    """Polite message staff can forward to a client to ask for the 50 ทวิ certificate."""
    inv = p.invoice.number if p.invoice else ""
    name = company.name_th or company.name_en
    return (f"เรียน {p.client.name}\n\n"
            f"ขอความกรุณาส่งหนังสือรับรองการหักภาษี ณ ที่จ่าย (50 ทวิ) สำหรับการชำระเงินวันที่ "
            f"{p.received_date:%d/%m}/{p.received_date.year + 543} ตามใบแจ้งหนี้ {inv} "
            f"ยอดภาษีหัก ณ ที่จ่าย {fmt(p.wht_amount)} บาท\n"
            f"ผู้ถูกหักภาษี: {name} เลขประจำตัวผู้เสียภาษี {company.tax_id}\n\n"
            f"ขอบพระคุณค่ะ/ครับ")


# ---------------------------------------------------------------------------
# Cash: what came in this month, what is still expected, and a 12-month rundown
def month_cashflow(db: Session, year: int, month: int, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    start, end = month_range(year, month)
    received = list(db.scalars(select(m.Payment).where(m.Payment.received_date >= start,
                                                       m.Payment.received_date <= end)
                               .order_by(m.Payment.received_date)))
    other = list(db.scalars(select(m.OtherIncome).where(m.OtherIncome.income_date >= start,
                                                        m.OtherIncome.income_date <= end)))
    expected = svc.expected_inflows(db, start, end)
    overdue_before = svc.expected_inflows(db, None, start - dt.timedelta(days=1))
    received_total = sum((p.amount_received for p in received), ZERO) + \
        sum((o.amount + o.vat_amount - o.wht_amount for o in other), ZERO)
    expected_total = sum((r["remaining_cash"] for r in expected), ZERO)
    late = [r for r in expected if r["due_date"] < today]
    return {"start": start, "end": end, "received": received, "other": other, "received_total": received_total,
            "expected": expected, "expected_total": expected_total, "late_in_month": late,
            "overdue_before": overdue_before,
            "overdue_before_total": sum((r["remaining_cash"] for r in overdue_before), ZERO)}


def _recurring_for_month(db: Session, year: int, month: int) -> Decimal:
    company = svc.get_company(db)
    total = ZERO
    for r in db.scalars(select(m.RecurringInvoice).where(m.RecurringInvoice.active.is_(True))):
        vat = company.vat_rate if company.vat_registered else ZERO
        total += r2(r.amount * (100 + vat) / 100)
    return total


def year_rundown(db: Session, year: int, today: dt.date | None = None) -> list[dict]:
    """One row per month. Past months: actual figures. Future months: what is scheduled to come in,
    recurring retainers, booked jobs not yet invoiced, and expenses at the recent average."""
    today = today or dt.date.today()
    # average monthly expenses over the last 3 full months
    recent = []
    y, mo = today.year, today.month
    for _ in range(3):
        y, mo = (y - 1, 12) if mo == 1 else (y, mo - 1)
        recent.append(summarize(db, *month_range(y, mo)).expenses)
    avg_exp = r2(sum(recent, ZERO) / 3)
    rows = []
    for mo in range(1, 13):
        start, end = month_range(year, mo)
        s = summarize(db, start, end)
        cf = month_cashflow(db, year, mo, today)
        past = end < today.replace(day=1)
        current = start <= today <= end
        future = start > today
        pipeline = ZERO
        for j in db.scalars(select(m.Job).where(m.Job.status.in_(["lead", "confirmed", "posted"]),
                                                m.Job.posting_date >= start, m.Job.posting_date <= end)):
            invoiced = db.scalar(select(m.Document.id).where(m.Document.job_id == j.id, m.Document.doc_type == m.INV,
                                                             m.Document.status != "void"))
            if not invoiced:
                pipeline += j.fee
        recurring = _recurring_for_month(db, year, mo) if future else ZERO
        proj_exp = avg_exp if future else s.expenses
        expected_cash = cf["expected_total"]
        rows.append({
            "month": mo, "past": past, "current": current, "future": future,
            "revenue": s.revenue, "expenses": s.expenses, "profit": s.profit, "cash_in": cf["received_total"],
            "expected_in": expected_cash, "pipeline": pipeline, "recurring": recurring,
            "projected_expenses": proj_exp,
            "projected_cash_in": (cf["received_total"] + expected_cash + recurring + pipeline) if not past else cf["received_total"],
            "projected_profit": (s.revenue + pipeline + r2(recurring * 100 / 107) - proj_exp) if future else s.profit,
            "vat_payable": s.vat_payable,
        })
    return rows
