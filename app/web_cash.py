"""Cash pages: payment schedules (deposits / instalments), this month's money in vs expected, year rundown."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from markupsafe import Markup, escape

from . import models as m
from . import reports, services
from .money import ZERO, month_name, parse_date
from .web import D, T, back, baht, get_doc, link, need, page, render

router = APIRouter()

STATUS = {"paid": ("ชำระแล้ว", "Paid", "paid"), "partial": ("ชำระบางส่วน", "Part paid", "partial"),
          "due": ("รอชำระ", "Due", "issued")}


def _pill(status, due, lang):
    if status != "paid" and due < dt.date.today():
        return Markup(f'<span class="pill overdue">{T("เกินกำหนด", "Overdue", lang)}</span>')
    th, en, cls = STATUS[status]
    return Markup(f'<span class="pill {cls}">{T(th, en, lang)}</span>')


@router.get("/documents/{did}/schedule", response_class=HTMLResponse)
@router.post("/documents/{did}/schedule", response_class=HTMLResponse)
@page
def schedule(request, db, user, form, did: int):
    lang = user.lang
    inv = get_doc(db, did)
    if request.method == "POST":
        items = []
        for i in range(1, 7):
            due = parse_date(form.get(f"due{i}") or "")
            pct, amt = D(form.get(f"pct{i}")), D(form.get(f"amt{i}"))
            if not due and pct is None and amt is None:
                continue
            items.append((form.get(f"label{i}") or "", pct, amt, due))
        services.set_schedule(db, user, inv, items)
        return back(f"/documents/{did}/schedule", T("บันทึกงวดชำระแล้ว", "Schedule saved", lang))
    rows = services.schedule_status(db, inv)
    blocks = [{"k": "html", "html": Markup(f'<p>{link(f"/documents/{did}", inv.label)} · {escape(inv.client.name)} · '
                                           f'{T("ยอดรวม", "Total", lang)} {baht(inv.total)}</p>')},
              {"k": "table", "head": [T("งวด", "Instalment", lang), T("ครบกำหนด", "Due", lang), T("ยอด (รวม VAT)", "Amount (incl. VAT)", lang),
                                      T("ชำระแล้ว", "Paid", lang), T("คงเหลือ (เงินสดที่คาดว่าจะได้)", "Left (expected cash)", lang),
                                      T("สถานะ", "Status", lang)],
               "rows": [[r["label"] or "-", f"{r['due_date']:%d/%m/%Y}", baht(r["amount"]), baht(r["paid"]),
                         baht(r["remaining_cash"]), _pill(r["status"], r["due_date"], lang)] for r in rows]}]
    if services.can(user, "draft_doc") and inv.status != "void":
        fields = []
        presets = [("มัดจำ / Deposit", "50"), ("ส่วนที่เหลือ / Balance", "50")]
        for i in range(1, 5):
            lbl, pct = presets[i - 1] if i <= 2 else ("", "")
            fields += [{"name": f"label{i}", "label": T(f"งวดที่ {i}", f"Instalment {i}", lang), "value": lbl},
                       {"name": f"pct{i}", "label": "%", "type": "number", "value": pct},
                       {"name": f"amt{i}", "label": T("หรือจำนวนเงิน (รวม VAT)", "or amount (incl. VAT)", lang), "type": "number"},
                       {"name": f"due{i}", "label": T("ครบกำหนด", "Due date", lang), "type": "date"}]
        blocks.append({"k": "form", "action": f"/documents/{did}/schedule",
                       "title": T("ตั้งมัดจำ / แบ่งงวดชำระ", "Set deposit / instalments", lang), "fields": fields,
                       "submit": T("บันทึก", "Save", lang)})
        blocks.append({"k": "html", "html": Markup(f'<p class="muted">{T("ใส่เป็น % ของยอดรวม หรือเป็นจำนวนเงิน งวดสุดท้ายจะปัดเศษให้ยอดรวมตรงกัน", "Use % of the total or an amount. The last instalment absorbs rounding so it adds up exactly.", lang)}</p>')})
    return render(request, db, user, T("งวดชำระ", "Payment schedule", lang), blocks, "documents")


@router.get("/cash", response_class=HTMLResponse)
@page
def cash(request, db, user, form):
    """This month: money in vs still expected. ?m=YYYY-MM"""
    need(user, "view_finance")
    lang = user.lang
    today = dt.date.today()
    y, mo = today.year, today.month
    q = request.query_params.get("m", "")
    if len(q) == 7:
        y, mo = int(q[:4]), int(q[5:])
    cf = reports.month_cashflow(db, y, mo, today)
    prev = (y - 1, 12) if mo == 1 else (y, mo - 1)
    nxt = (y + 1, 1) if mo == 12 else (y, mo + 1)
    nav = Markup(f'<div class="actions"><a class="btn" href="/cash?m={prev[0]}-{prev[1]:02d}">‹</a>'
                 f'<b style="padding:10px">{month_name(mo, lang)} {y if lang == "en" else y + 543}</b>'
                 f'<a class="btn" href="/cash?m={nxt[0]}-{nxt[1]:02d}">›</a></div>')
    blocks = [{"k": "html", "html": nav},
              {"k": "kpis", "items": [(T("รับเงินแล้ว", "Received", lang), baht(cf["received_total"]), "inc"),
                                      (T("ยังรอรับในเดือนนี้", "Still expected this month", lang), baht(cf["expected_total"]), ""),
                                      (T("ค้างจากเดือนก่อน", "Overdue from earlier", lang), baht(cf["overdue_before_total"]), "warn")]},
              {"k": "h", "text": T("รับเงินแล้ว", "Received", lang)},
              {"k": "table", "head": [T("วันที่", "Date", lang), T("ลูกค้า", "Client", lang), T("ใบแจ้งหนี้", "Invoice", lang),
                                      T("เงินเข้า", "Cash", lang), "WHT"],
               "rows": [[f"{p.received_date:%d/%m}", p.client.name,
                         link(f"/documents/{p.invoice_id}", p.invoice.number) if p.invoice else "", baht(p.amount_received),
                         baht(p.wht_amount)] for p in cf["received"]] +
                       [[f"{o.income_date:%d/%m}", o.source, T("รายได้อื่น", "Other income", lang),
                         baht(o.amount + o.vat_amount - o.wht_amount), baht(o.wht_amount)] for o in cf["other"]]},
              {"k": "h", "text": T("ยังรอรับ", "Still expected", lang)},
              {"k": "table", "head": [T("ครบกำหนด", "Due", lang), T("ลูกค้า", "Client", lang), T("งวด", "Instalment", lang),
                                      T("ใบแจ้งหนี้", "Invoice", lang), T("เงินสดที่คาดว่าจะได้", "Expected cash", lang), ""],
               "rows": [[f"{r['due_date']:%d/%m}", r["client"].name, r["label"] or "-",
                         link(f"/documents/{r['invoice'].id}/schedule", r["invoice"].number),
                         baht(r["remaining_cash"]), _pill(r["status"], r["due_date"], lang)] for r in cf["expected"]]}]
    if cf["overdue_before"]:
        blocks += [{"k": "h", "text": T("ค้างชำระจากเดือนก่อน", "Overdue from earlier months", lang)},
                   {"k": "table", "head": [T("ครบกำหนด", "Due", lang), T("ลูกค้า", "Client", lang), T("ใบแจ้งหนี้", "Invoice", lang),
                                           T("เงินสดที่คาดว่าจะได้", "Expected cash", lang)],
                    "rows": [[f"{r['due_date']:%d/%m/%Y}", r["client"].name,
                              link(f"/documents/{r['invoice'].id}/schedule", r["invoice"].number), baht(r["remaining_cash"])]
                             for r in cf["overdue_before"]]}]
    return render(request, db, user, T("เงินเข้าเดือนนี้", "Cash this month", lang), blocks, "cash")


@router.get("/year", response_class=HTMLResponse)
@page
def year(request, db, user, form):
    need(user, "view_finance")
    lang = user.lang
    today = dt.date.today()
    y = int(request.query_params.get("y") or today.year)
    rows = reports.year_rundown(db, y, today)
    nav = Markup(f'<div class="actions"><a class="btn" href="/year?y={y - 1}">‹ {y - 1 if lang == "en" else y + 542}</a>'
                 f'<b style="padding:10px">{y if lang == "en" else y + 543}</b>'
                 f'<a class="btn" href="/year?y={y + 1}">{y + 1 if lang == "en" else y + 544} ›</a></div>')
    tot = {k: sum((r[k] for r in rows), ZERO) for k in ("revenue", "expenses", "profit", "cash_in", "expected_in",
                                                         "pipeline", "projected_profit", "projected_cash_in")}
    actual_rows = [r for r in rows if not r["future"]]
    blocks = [{"k": "html", "html": nav},
              {"k": "kpis", "items": [
                  (T("รายได้จริงถึงวันนี้", "Revenue so far", lang), baht(sum((r["revenue"] for r in actual_rows), ZERO)), "inc"),
                  (T("กำไรจริงถึงวันนี้", "Profit so far", lang), baht(sum((r["profit"] for r in actual_rows), ZERO)), ""),
                  (T("ยังรอรับทั้งปี", "Still to collect this year", lang), baht(tot["expected_in"]), ""),
                  (T("งานที่ยังไม่วางบิล", "Booked, not yet invoiced", lang), baht(tot["pipeline"]), ""),
                  (T("กำไรคาดการณ์ทั้งปี", "Projected profit for the year", lang), baht(tot["projected_profit"]), "inc")]},
              {"k": "table", "head": [T("เดือน", "Month", lang), T("รายได้", "Revenue", lang), T("ค่าใช้จ่าย", "Expenses", lang),
                                      T("กำไร", "Profit", lang), T("เงินเข้าแล้ว", "Cash in", lang), T("รอรับ", "Expected", lang),
                                      T("งานจองแล้ว", "Booked jobs", lang), T("รายเดือนประจำ", "Retainers", lang),
                                      T("กำไร (คาดการณ์)", "Profit (projected)", lang), ""],
               "rows": [[Markup(f'<a href="/cash?m={y}-{r["month"]:02d}">{escape(month_name(r["month"], lang))}</a>'),
                         baht(r["revenue"]), baht(r["projected_expenses"] if r["future"] else r["expenses"]),
                         baht(r["profit"]), baht(r["cash_in"]), baht(r["expected_in"]), baht(r["pipeline"]),
                         baht(r["recurring"]), baht(r["projected_profit"]),
                         Markup('<span class="pill issued">' + (T("คาดการณ์", "Forecast", lang) if r["future"]
                                else T("เดือนนี้", "This month", lang) if r["current"] else T("จริง", "Actual", lang)) + "</span>")]
                        for r in rows]},
              {"k": "html", "html": Markup(f'<p class="muted">{T("เดือนในอนาคต: รอรับ = งวดชำระที่ครบกำหนด, งานจองแล้ว = งานที่ยังไม่ออกใบแจ้งหนี้ตามวันโพสต์, ค่าใช้จ่าย = ค่าเฉลี่ย 3 เดือนล่าสุด", "Future months: expected = instalments falling due, booked jobs = jobs not yet invoiced by posting date, expenses = average of the last 3 months.", lang)}</p>')}]
    return render(request, db, user, T("ภาพรวมทั้งปี", "Year rundown", lang), blocks, "year")
