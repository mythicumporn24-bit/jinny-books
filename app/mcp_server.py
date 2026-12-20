"""MCP server so Claude Code / Claude Desktop can read the books (and write drafts only).

Run:  python -m app.mcp_server            (stdio transport)
Needs the optional package `mcp`  (pip install mcp).

Env:
  MCP_ACT_AS_USER_ID  - user id (owner or staff) used for the draft-only write tools.
                        Without it the server is strictly read-only.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
from decimal import Decimal

from sqlalchemy import select

from . import models as m
from . import reports
from . import services as svc
from .db import SessionLocal, init_db


def _j(obj) -> str:
    def conv(o):
        if isinstance(o, Decimal):
            return str(o)
        if isinstance(o, (dt.date, dt.datetime)):
            return o.isoformat()
        if dataclasses.is_dataclass(o):
            return dataclasses.asdict(o)
        return str(o)
    return json.dumps(obj, default=conv, ensure_ascii=False, indent=1)


def _date(s: str | None, default: dt.date) -> dt.date:
    return dt.date.fromisoformat(s) if s else default


def _actor(db):
    uid = os.getenv("MCP_ACT_AS_USER_ID", "").strip()
    if not uid.isdigit():
        raise PermissionError("write tools disabled: set MCP_ACT_AS_USER_ID to an owner or staff user id")
    u = db.get(m.User, int(uid))
    if not u or not u.active or u.role not in (m.OWNER, m.STAFF):
        raise PermissionError("MCP_ACT_AS_USER_ID must be an active owner or staff user")
    return u


# ---------------------------------------------------------------------------
# Plain functions (testable without the mcp package)
def summary(start: str = "", end: str = "") -> str:
    today = dt.date.today()
    with SessionLocal() as db:
        s = reports.summarize(db, _date(start, today.replace(day=1)), _date(end, today))
        d = dataclasses.asdict(s)
        d.update(revenue=s.revenue, profit=s.profit, vat_payable=s.vat_payable)
        return _j(d)


def open_invoices() -> str:
    with SessionLocal() as db:
        return _j([{"number": i.number, "client": i.client.name, "issue_date": i.issue_date, "due_date": i.due_date,
                    "total": i.total, "net_expected": i.net_expected, "balance": b} for i, b in svc.open_invoices(db)])


def missing_50_tawi() -> str:
    with SessionLocal() as db:
        return _j([{"payment_id": p.id, "client": p.client.name, "invoice": p.invoice.number if p.invoice else None,
                    "received_date": p.received_date, "wht_amount": p.wht_amount, "status": p.tawi50_status,
                    "last_reminded": p.tawi50_last_reminded} for p in svc.missing_tawi50(db)])


def expenses_for_month(year: int, month: int) -> str:
    with SessionLocal() as db:
        start, end = reports.month_range(year, month)
        rows = db.scalars(select(m.Expense).where(m.Expense.expense_date >= start, m.Expense.expense_date <= end)
                          .order_by(m.Expense.expense_date)).all()
        return _j([{"id": e.id, "date": e.expense_date, "vendor": e.vendor, "category": e.category,
                    "before_vat": e.amount_before_vat, "vat": e.vat_amount, "total": e.total,
                    "vat_claimable": e.input_vat_claimable, "wht": e.wht_amount, "tax_invoice_no": e.tax_invoice_no,
                    "has_receipt": bool(e.receipt_path), "reviewed": e.reviewed} for e in rows])


def tax_estimate(year: int) -> str:
    with SessionLocal() as db:
        te = reports.tax_estimate(db, year)
        d = dataclasses.asdict(te)
        d["balance_after_credits"] = te.balance_after_credits
        return _j(d)


def vat_report(year: int, month: int) -> str:
    with SessionLocal() as db:
        return _j({"sales": reports.sales_tax_rows(db, year, month),
                   "purchases": reports.purchase_tax_rows(db, year, month)})


def month_close_check(year: int, month: int) -> str:
    with SessionLocal() as db:
        return _j(svc.month_close_problems(db, year, month))


def search_clients(query: str) -> str:
    with SessionLocal() as db:
        return _j([{"id": c.id, "name": c.name, "tax_id": c.tax_id, "branch": c.branch, "email": c.email,
                    "uses_e_wht": c.uses_e_wht} for c in svc.find_client(db, query)])


def draft_invoice(client: str, description: str, amount: float, wht_percent: float | None = None) -> str:
    with SessionLocal() as db:
        user = _actor(db)
        found = svc.find_client(db, client)
        if len(found) != 1:
            return _j({"error": "client not found or ambiguous", "matches": [c.name for c in found]})
        doc = svc.create_document(db, user, m.INV, found[0], [(description, Decimal(1), Decimal(str(amount)))],
                                  wht_rate=Decimal(str(wht_percent)) if wht_percent is not None else None,
                                  source="mcp")
        db.commit()
        return _j({"draft_id": doc.id, "status": doc.status, "subtotal": doc.subtotal, "vat": doc.vat_amount,
                   "total": doc.total, "wht": doc.wht_amount, "net_expected": doc.net_expected,
                   "note": "Draft only. The owner must confirm it in the app or chat before it gets a number."})


def log_expense(date: str, vendor: str, total: float, vat_included: bool = False, category: str = "other",
                description: str = "", vendor_tax_id: str = "", tax_invoice_no: str = "") -> str:
    with SessionLocal() as db:
        user = _actor(db)
        e = svc.add_expense(db, user, dt.date.fromisoformat(date), vendor, Decimal(str(total)),
                            vat_included=vat_included, category=category, description=description,
                            vendor_tax_id=vendor_tax_id, tax_invoice_no=tax_invoice_no, source="mcp")
        db.commit()
        return _j({"expense_id": e.id, "before_vat": e.amount_before_vat, "vat": e.vat_amount, "total": e.total})


READ_TOOLS = [summary, open_invoices, missing_50_tawi, expenses_for_month, tax_estimate, vat_report,
              month_close_check, search_clients]
WRITE_TOOLS = [draft_invoice, log_expense]


def _server_class():
    """mcp 2.x calls it MCPServer; mcp 1.x calls it FastMCP. Support both."""
    try:
        from mcp.server.mcpserver import MCPServer
        return MCPServer
    except ImportError:
        from mcp.server.fastmcp import FastMCP
        return FastMCP


def build():
    cls = _server_class()
    server = cls("noonbooks", instructions=(
        "Bookkeeping for a small Thai company (THB, VAT 7%, withholding tax, 50 ทวิ). Read tools are safe. "
        "Write tools only create DRAFT invoices or expenses; nothing is ever issued or voided from here. "
        "Dates are YYYY-MM-DD (Gregorian)."))
    try:
        from mcp.types import ToolAnnotations
        ro = ToolAnnotations(readOnlyHint=True)
    except Exception:  # noqa: BLE001
        ro = None
    for fn in READ_TOOLS:
        try:
            server.tool(annotations=ro)(fn)
        except TypeError:
            server.tool()(fn)
    for fn in WRITE_TOOLS:
        server.tool()(fn)
    return server


def main():
    init_db()
    build().run()  # stdio


if __name__ == "__main__":
    main()
