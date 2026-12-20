"""Business operations. Every change goes through here, so rules and the audit log apply
the same way from the dashboard and from LINE."""
from __future__ import annotations

import datetime as dt
import secrets
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .money import ZERO, D, r2
from .tax import compute_amounts, guess_wht_from_cash, vat_applies

# ---------------------------------------------------------------------------
# Permissions
PERMISSIONS: dict[str, set[str]] = {
    "draft_doc": {m.OWNER, m.STAFF},
    "confirm_doc": {m.OWNER},
    "void_doc": {m.OWNER},
    "record_payment": {m.OWNER, m.STAFF, m.ACCOUNTANT},
    "add_expense": {m.OWNER, m.STAFF, m.ACCOUNTANT},
    "mark_50": {m.OWNER, m.STAFF, m.ACCOUNTANT},
    "review_expense": {m.OWNER, m.ACCOUNTANT},
    "view_finance": {m.OWNER, m.ACCOUNTANT},
    "lock_month": {m.OWNER, m.ACCOUNTANT},
    "manage_users": {m.OWNER},
    "manage_clients": {m.OWNER, m.STAFF, m.ACCOUNTANT},
    "manage_jobs": {m.OWNER, m.STAFF},
    "view_jobs": {m.OWNER, m.STAFF, m.ACCOUNTANT, m.VIEWER},
    "export": {m.OWNER, m.ACCOUNTANT},
    "edit_settings": {m.OWNER},
    "register_group": {m.OWNER},
}


class PermissionDenied(Exception):
    pass


class BookError(Exception):
    """A rule of the book was broken (locked month, wrong status...)."""


def can(user: m.User | None, action: str) -> bool:
    return bool(user and user.active and user.role in PERMISSIONS.get(action, set()))


def require(user: m.User | None, action: str) -> None:
    if not can(user, action):
        raise PermissionDenied(action)


# ---------------------------------------------------------------------------
def get_company(db: Session) -> m.Company:
    c = db.get(m.Company, 1)
    if c is None:
        c = m.Company(id=1)
        db.add(c)
        db.flush()
    return c


def audit(db: Session, user: m.User | None, action: str, entity: str = "", entity_id: int | None = None,
          detail: str = "", source: str = "web") -> None:
    db.add(m.AuditLog(user_id=user.id if user else None, action=action, entity=entity,
                      entity_id=entity_id, detail=detail[:2000], source=source))


def is_month_locked(db: Session, d: dt.date) -> bool:
    return db.scalar(select(m.MonthLock).where(m.MonthLock.year == d.year, m.MonthLock.month == d.month)) is not None


def ensure_open(db: Session, d: dt.date) -> None:
    if is_month_locked(db, d):
        raise BookError(f"month_locked:{d.year}-{d.month:02d}")


def lock_month(db: Session, user: m.User, year: int, month: int) -> None:
    require(user, "lock_month")
    if db.scalar(select(m.MonthLock).where(m.MonthLock.year == year, m.MonthLock.month == month)):
        return
    problems = month_close_problems(db, year, month)
    if problems["draft_receipts"]:
        # tax invoices must be issued when paid; a closed month can't hide unissued ones
        raise BookError("draft_receipts_in_month")
    db.add(m.MonthLock(year=year, month=month, locked_by_id=user.id))
    audit(db, user, "lock_month", "month", None, f"{year}-{month:02d}")


def month_close_problems(db: Session, year: int, month: int) -> dict:
    import calendar
    start, end = dt.date(year, month, 1), dt.date(year, month, calendar.monthrange(year, month)[1])
    drafts = db.scalars(select(m.Document).where(m.Document.doc_type == m.RC, m.Document.status == "draft",
                                                 m.Document.issue_date >= start, m.Document.issue_date <= end)).all()
    unreviewed = db.scalars(select(m.Expense).where(m.Expense.reviewed.is_(False), m.Expense.expense_date >= start,
                                                    m.Expense.expense_date <= end)).all()
    no_receipt = db.scalars(select(m.Expense).where(m.Expense.receipt_path == "", m.Expense.expense_date >= start,
                                                    m.Expense.expense_date <= end)).all()
    inbox = db.scalars(select(m.ReceiptInbox).where(m.ReceiptInbox.status == "new")).all()
    return {"draft_receipts": list(drafts), "unreviewed_expenses": list(unreviewed),
            "expenses_without_receipt": list(no_receipt), "inbox_new": list(inbox)}


def unlock_month(db: Session, user: m.User, year: int, month: int) -> None:
    if user.role != m.OWNER:
        raise PermissionDenied("unlock_month")
    lock = db.scalar(select(m.MonthLock).where(m.MonthLock.year == year, m.MonthLock.month == month))
    if lock:
        db.delete(lock)
        audit(db, user, "unlock_month", "month", None, f"{year}-{month:02d}")


# ---------------------------------------------------------------------------
# Users and seats
def active_seat_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(m.User).where(m.User.active.is_(True))) or 0


def new_link_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def add_user(db: Session, actor: m.User | None, name: str, role: str, lang: str = "th") -> m.User:
    if actor is not None:
        require(actor, "manage_users")
    if role not in m.ROLES:
        raise BookError("bad_role")
    company = get_company(db)
    if active_seat_count(db) >= company.max_seats:
        raise BookError("no_seats")
    u = m.User(display_name=name.strip(), role=role, lang=lang, link_code=new_link_code())
    db.add(u)
    db.flush()
    audit(db, actor, "add_user", "user", u.id, f"{name} as {role}")
    return u


def link_account(db: Session, code: str, channel: str, external_id: str, private_chat_id: str = "") -> m.User | None:
    """Connect a messaging-app account to a user with their one-time code."""
    code = code.strip()
    if not code or not external_id:
        return None
    u = db.scalar(select(m.User).where(m.User.link_code == code, m.User.active.is_(True)))
    if not u:
        return None
    old = db.scalar(select(m.Identity).where(m.Identity.channel == channel, m.Identity.external_id == external_id))
    if old:
        db.delete(old)
        db.flush()
    mine = u.identity(channel)
    if mine:
        db.delete(mine)
        db.flush()
    db.add(m.Identity(user_id=u.id, channel=channel, external_id=external_id, private_chat_id=private_chat_id))
    u.link_code = None
    if not any(i.channel == u.preferred_channel for i in u.identities):
        u.preferred_channel = channel
    db.flush()
    db.refresh(u)
    audit(db, u, "link_account", "user", u.id, channel, source=channel)
    return u


def user_by_identity(db: Session, channel: str, external_id: str | None) -> m.User | None:
    if not external_id:
        return None
    ident = db.scalar(select(m.Identity).where(m.Identity.channel == channel, m.Identity.external_id == external_id))
    if ident and ident.user.active:
        return ident.user
    return None


# ---------------------------------------------------------------------------
# Clients
def find_client(db: Session, text: str) -> list[m.Client]:
    text = text.strip()
    if not text:
        return []
    exact = db.scalars(select(m.Client).where(
        (func.lower(m.Client.name) == text.lower()) | (func.lower(m.Client.name_en) == text.lower())
        | (m.Client.tax_id == text))).all()
    if exact:
        return list(exact)
    like = f"%{text.lower()}%"
    return list(db.scalars(select(m.Client).where(
        func.lower(m.Client.name).like(like) | func.lower(m.Client.name_en).like(like))).all())


def upsert_client(db: Session, user: m.User | None, name: str, **fields) -> m.Client:
    if user is not None:
        require(user, "manage_clients")
    tax_id = (fields.get("tax_id") or "").replace("-", "").replace(" ", "")
    if tax_id and (len(tax_id) != 13 or not tax_id.isdigit()):
        raise BookError("bad_tax_id")
    c = None
    if tax_id:
        c = db.scalar(select(m.Client).where(m.Client.tax_id == tax_id))
    if c is None:
        c = db.scalar(select(m.Client).where(func.lower(m.Client.name) == name.strip().lower()))
    if c is None:
        c = m.Client(name=name.strip())
        db.add(c)
    for k, v in fields.items():
        if v is not None and hasattr(c, k):
            setattr(c, k, v)
    if tax_id:
        c.tax_id = tax_id
    db.flush()
    audit(db, user, "save_client", "client", c.id, c.name)
    return c


# ---------------------------------------------------------------------------
# Documents
PREFIX = {m.QT: "QT", m.INV: "INV", m.RC: "RC", m.CN: "CN", m.DN: "DN"}


def next_number(db: Session, doc_type: str, year: int) -> str:
    counter = db.scalar(select(m.Counter).where(m.Counter.doc_type == doc_type, m.Counter.year == year))
    if counter is None:
        counter = m.Counter(doc_type=doc_type, year=year, last=0)
        db.add(counter)
    counter.last += 1
    db.flush()
    return f"{PREFIX[doc_type]}{year + 543}-{counter.last:04d}"


def create_document(db: Session, user: m.User | None, doc_type: str, client: m.Client,
                    lines: list[tuple[str, Decimal, Decimal]], issue_date: dt.date | None = None,
                    due_date: dt.date | None = None, wht_rate=None, job: m.Job | None = None,
                    ref: m.Document | None = None, notes: str = "", reason: str = "",
                    source: str = "web", source_group_id: str | None = None,
                    vat_rate=None) -> m.Document:
    if doc_type not in m.DOC_TYPES:
        raise BookError("bad_doc_type")
    if user is not None:
        require(user, "draft_doc")
    if not lines:
        raise BookError("no_lines")
    company = get_company(db)
    issue_date = issue_date or dt.date.today()
    if doc_type in (m.CN, m.DN):
        # s.86/9-86/10: a credit/debit note adjusts an issued tax invoice and must state the reason
        if not ref or ref.doc_type != m.RC or ref.status != "issued":
            raise BookError("cn_dn_needs_issued_tax_invoice")
        if not reason.strip():
            raise BookError("cn_dn_needs_reason")
        if vat_rate is None:
            vat_rate = ref.vat_rate
        if wht_rate is None:
            wht_rate = ZERO
    if vat_rate is None:
        vat_rate = company.vat_rate if vat_applies(company, issue_date) else ZERO
    if wht_rate is None:
        wht_rate = client.wht_rate if client.wht_rate is not None else company.default_wht_rate
    if doc_type == m.QT:
        wht_rate = D(wht_rate)
    if doc_type == m.INV and due_date is None:
        due_date = issue_date + dt.timedelta(days=company.payment_terms_days)
    doc = m.Document(doc_type=doc_type, client_id=client.id, job_id=job.id if job else None,
                     ref_document_id=ref.id if ref else None, issue_date=issue_date, due_date=due_date,
                     lang=client.doc_lang or "th", notes=notes, reason=reason,
                     created_by_id=user.id if user else None, source_group_id=source_group_id)
    subtotal = ZERO
    for i, (desc, qty, price) in enumerate(lines):
        qty, price = D(qty), r2(price)
        amount = r2(qty * price)
        subtotal += amount
        doc.lines.append(m.DocumentLine(position=i, description=desc, quantity=qty, unit_price=price, amount=amount))
    a = compute_amounts(subtotal, vat_rate, wht_rate)
    doc.subtotal, doc.vat_rate, doc.vat_amount, doc.total = a.subtotal, a.vat_rate, a.vat_amount, a.total
    doc.wht_rate, doc.wht_amount, doc.net_expected = a.wht_rate, a.wht_amount, a.net_expected
    db.add(doc)
    db.flush()
    audit(db, user, "draft_document", "document", doc.id, f"{doc_type} {client.name} {a.total}", source)
    return doc


def confirm_document(db: Session, user: m.User, doc: m.Document, source: str = "web") -> m.Document:
    require(user, "confirm_doc")
    if doc.status != "draft":
        raise BookError("not_draft")
    ensure_open(db, doc.issue_date)
    if doc.doc_type in (m.RC, m.CN, m.DN) and doc.vat_rate > 0 and not doc.client.is_individual:
        # a full tax invoice needs the buyer's tax ID and branch
        if not doc.client.tax_id or not doc.client.branch:
            raise BookError("client_tax_id_required")
    doc.number = next_number(db, doc.doc_type, doc.issue_date.year)
    doc.status = "issued"
    doc.confirmed_by_id = user.id
    doc.issued_at = m.now()
    audit(db, user, "issue_document", "document", doc.id, doc.number, source)
    return doc


def delete_draft(db: Session, user: m.User, doc: m.Document) -> None:
    if doc.status != "draft":
        raise BookError("not_draft")
    if not (can(user, "confirm_doc") or doc.created_by_id == user.id):
        raise PermissionDenied("delete_draft")
    db.query(m.Payment).filter(m.Payment.receipt_id == doc.id).update({m.Payment.receipt_id: None})
    audit(db, user, "delete_draft", "document", doc.id, doc.label)
    db.delete(doc)


def void_document(db: Session, user: m.User, doc: m.Document, reason: str, source: str = "web") -> None:
    require(user, "void_doc")
    if doc.status != "issued":
        raise BookError("not_issued")
    ensure_open(db, doc.issue_date)
    if not reason.strip():
        raise BookError("void_needs_reason")
    doc.status = "void"
    doc.reason = reason
    audit(db, user, "void_document", "document", doc.id, f"{doc.number}: {reason}", source)
    if doc.doc_type == m.RC:
        # the payment still happened, so a replacement tax invoice is needed
        for p in db.scalars(select(m.Payment).where(m.Payment.receipt_id == doc.id)):
            p.receipt_id = None


def reissue_receipt(db: Session, user: m.User, payment: m.Payment, replaces: m.Document | None = None) -> m.Document:
    """New receipt / tax invoice for a payment whose receipt was voided."""
    require(user, "record_payment")
    if payment.receipt_id:
        raise BookError("payment_has_receipt")
    inv = payment.invoice
    gross = payment.amount_received + payment.wht_amount + payment.bank_fee
    rc = _receipt_for(db, user, inv, gross, payment.wht_rate, payment.wht_amount, payment.received_date,
                      inv.vat_rate, full=False, source="web", source_group_id=None)
    if replaces:
        rc.notes = f"ออกแทนฉบับเดิมเลขที่ {replaces.number} / Replaces {replaces.number}"
    payment.receipt_id = rc.id
    return rc


def convert_quote(db: Session, user: m.User, quote: m.Document) -> m.Document:
    """Quotation -> draft invoice with the same lines."""
    if quote.doc_type != m.QT:
        raise BookError("not_quote")
    lines = [(ln.description, ln.quantity, ln.unit_price) for ln in quote.lines]
    return create_document(db, user, m.INV, quote.client, lines, wht_rate=quote.wht_rate, job=quote.job,
                           ref=quote, notes=quote.notes)


def documents_paid_gross(db: Session, invoice: m.Document) -> Decimal:
    """Gross amount settled on an invoice (cash + withholding)."""
    rows = db.scalars(select(m.Payment).where(m.Payment.invoice_id == invoice.id)).all()
    return r2(sum((p.amount_received + p.wht_amount + p.bank_fee for p in rows), ZERO))


def credit_total(db: Session, invoice: m.Document) -> Decimal:
    receipt_ids = [r for r in db.scalars(select(m.Document.id).where(m.Document.ref_document_id == invoice.id,
                                                                    m.Document.doc_type == m.RC))]
    if not receipt_ids:
        return ZERO
    rows = db.scalars(select(m.Document).where(m.Document.ref_document_id.in_(receipt_ids),
                                               m.Document.doc_type.in_([m.CN, m.DN]),
                                               m.Document.status == "issued")).all()
    total = ZERO
    for d in rows:
        total += -d.total if d.doc_type == m.CN else d.total
    return total


def invoice_balance(db: Session, invoice: m.Document) -> Decimal:
    return r2(invoice.total + credit_total(db, invoice) - documents_paid_gross(db, invoice))


def _receipt_for(db: Session, user: m.User, invoice: m.Document, gross: Decimal, wht_rate, wht_amount: Decimal,
                 received_date: dt.date, vat_rate, full: bool, source: str, source_group_id: str | None) -> m.Document:
    """Draft (or auto-issued) receipt / tax invoice whose total is exactly the gross amount settled."""
    base = r2(gross * 100 / (100 + vat_rate)) if vat_rate else gross
    if full:
        lines = [(ln.description, ln.quantity, ln.unit_price) for ln in invoice.lines]
    else:
        lines = [(f"ชำระตาม {invoice.number} / Payment for {invoice.number}", Decimal(1), base)]
    rc = create_document(db, None, m.RC, invoice.client, lines, issue_date=received_date, wht_rate=wht_rate,
                         job=invoice.job, ref=invoice, source=source, source_group_id=source_group_id,
                         vat_rate=vat_rate)
    # force the totals to match the money exactly (no 0.01 drift)
    rc.subtotal = base
    rc.vat_amount = gross - base
    rc.total = gross
    rc.wht_amount = wht_amount
    rc.net_expected = gross - wht_amount
    rc.created_by_id = user.id
    company = get_company(db)
    if company.auto_issue_receipts and can(user, "record_payment"):
        # The payment date is the VAT tax point for services, so the tax invoice is issued at once.
        try:
            ensure_open(db, rc.issue_date)
            if not (rc.vat_rate > 0 and not rc.client.is_individual and not rc.client.tax_id):
                rc.number = next_number(db, m.RC, rc.issue_date.year)
                rc.status = "issued"
                rc.confirmed_by_id = user.id
                rc.issued_at = m.now()
                audit(db, user, "auto_issue_receipt", "document", rc.id, rc.number, source)
        except BookError:
            pass
    return rc


def record_payment(db: Session, user: m.User, invoice: m.Document, cash_received, received_date: dt.date | None = None,
                   wht_rate=None, slip_path: str = "", method: str = "transfer", source: str = "web",
                   source_group_id: str | None = None, make_receipt: bool = True, bank_fee=ZERO) -> m.Payment:
    """Money arrived for an invoice. Works out withholding, starts 50 ทวิ tracking and makes the receipt."""
    require(user, "record_payment")
    if invoice.doc_type != m.INV or invoice.status != "issued":
        raise BookError("not_issued_invoice")
    received_date = received_date or dt.date.today()
    ensure_open(db, received_date)
    company = get_company(db)
    if vat_applies(company, received_date) and invoice.vat_rate == 0:
        # VAT on services is due when paid; this invoice was priced without VAT.
        raise BookError("vat_started_reissue_invoice")
    cash = r2(cash_received)
    fee = r2(bank_fee)
    if cash <= 0:
        raise BookError("bad_amount")
    balance = invoice_balance(db, invoice)
    if wht_rate is None:
        # assume full payment of the remaining balance and work back the withholding
        ratio = balance / invoice.total if invoice.total else Decimal(1)
        wht, rate = guess_wht_from_cash(invoice.subtotal * ratio, balance, cash + fee)
        if wht > 0 and rate not in (Decimal("1"), Decimal("1.5"), Decimal("2"), Decimal("3"), Decimal("5")):
            rate = invoice.wht_rate
            wht = None
    else:
        rate, wht = D(wht_rate), None
    vat_rate = invoice.vat_rate
    if wht is None:
        base = r2((cash + fee) / (1 + vat_rate / 100 - rate / 100))
        wht = r2(base * rate / 100)
    gross = cash + fee + wht
    if gross > balance + Decimal("1.00"):
        raise BookError(f"overpaid:{balance}")
    if wht <= 0:
        status = "not_required"
    elif invoice.client.uses_e_wht or rate == Decimal("1"):
        status = "e_wht_verify"  # e-Withholding: no paper certificate, check the RD record instead
    else:
        status = "pending"
    p = m.Payment(client_id=invoice.client_id, invoice_id=invoice.id, received_date=received_date,
                  amount_received=cash, bank_fee=fee, wht_rate=rate, wht_amount=wht, method=method,
                  slip_path=slip_path, tawi50_status=status, created_by_id=user.id)
    db.add(p)
    db.flush()
    audit(db, user, "record_payment", "payment", p.id, f"{invoice.number} cash {cash} wht {wht} fee {fee}", source)
    if make_receipt:
        first_payment = documents_paid_gross(db, invoice) == gross
        no_adjustments = credit_total(db, invoice) == 0
        full = first_payment and no_adjustments and abs(gross - invoice.total) <= Decimal("0.01")
        rc = _receipt_for(db, user, invoice, gross, rate, wht, received_date, vat_rate, full, source, source_group_id)
        p.receipt_id = rc.id
    return p


def mark_tawi50(db: Session, user: m.User, payment: m.Payment, path: str = "", received_date: dt.date | None = None,
                source: str = "web") -> None:
    require(user, "mark_50")
    payment.tawi50_status = "received"
    payment.tawi50_received_date = received_date or dt.date.today()
    if path:
        payment.tawi50_path = path
    audit(db, user, "tawi50_received", "payment", payment.id, "", source)


def missing_tawi50(db: Session) -> list[m.Payment]:
    return list(db.scalars(select(m.Payment).where(m.Payment.tawi50_status.in_(["pending", "e_wht_verify"]))
                           .order_by(m.Payment.received_date)).all())


def open_invoices(db: Session) -> list[tuple[m.Document, Decimal]]:
    invs = db.scalars(select(m.Document).where(m.Document.doc_type == m.INV, m.Document.status == "issued")
                      .order_by(m.Document.due_date)).all()
    out = []
    for inv in invs:
        bal = invoice_balance(db, inv)
        if bal > Decimal("1.00"):
            out.append((inv, bal))
    return out


def find_document(db: Session, text: str) -> m.Document | None:
    text = text.strip().upper()
    if not text:
        return None
    doc = db.scalar(select(m.Document).where(func.upper(m.Document.number) == text))
    if doc:
        return doc
    if text.startswith("DRAFT-"):
        try:
            return db.get(m.Document, int(text.rsplit("-", 1)[1]))
        except ValueError:
            return None
    # allow short forms like INV-0003 or 0003 of the current year
    candidates = db.scalars(select(m.Document).where(m.Document.number.like(f"%{text[-4:]}"))
                            .order_by(m.Document.id.desc())).all()
    for c in candidates:
        if c.number and (text in c.number or c.number.endswith(text)):
            return c
    return None


# ---------------------------------------------------------------------------
# Expenses
def add_expense(db: Session, user: m.User, expense_date: dt.date, vendor: str, total, vat_included: bool = False,
                vat_amount=None, category: str = "other", description: str = "", vendor_tax_id: str = "",
                tax_invoice_no: str = "", wht_rate=ZERO, payee_type: str = "company", receipt_path: str = "",
                job: m.Job | None = None, source: str = "web", source_group_id: str | None = None,
                paid_date: dt.date | None = None, payee_address: str = "", income_type: str = "40(2)",
                is_foreign_service: bool = False, vendor_branch: str = "", paid: bool = True,
                receipt_inbox_id: int | None = None) -> m.Expense:
    require(user, "add_expense")
    ensure_open(db, expense_date)
    total = r2(total)
    if total <= 0:
        raise BookError("bad_amount")
    company = get_company(db)
    if vat_amount is not None:
        vat = r2(vat_amount)
    elif vat_included:
        vat = r2(total - total * 100 / (100 + company.vat_rate))
    else:
        vat = ZERO
    base = total - vat
    wht = r2(base * D(wht_rate) / 100)
    vendor_tax_id = (vendor_tax_id or "").replace("-", "").replace(" ", "")
    claimable = bool(vat > 0 and vendor_tax_id and tax_invoice_no and vat_applies(company, expense_date))
    e = m.Expense(expense_date=expense_date, vendor=vendor.strip(), vendor_tax_id=vendor_tax_id,
                  vendor_branch=vendor_branch, tax_invoice_no=tax_invoice_no,
                  category=category if category in m.EXPENSE_CATEGORIES else "other",
                  description=description, amount_before_vat=base, vat_amount=vat, total=total,
                  input_vat_claimable=claimable, wht_rate=D(wht_rate), wht_amount=wht, payee_type=payee_type,
                  payee_address=payee_address, income_type=income_type, paid=paid,
                  paid_date=(paid_date or expense_date) if paid else None, is_foreign_service=is_foreign_service,
                  receipt_path=receipt_path, receipt_inbox_id=receipt_inbox_id, job_id=job.id if job else None,
                  created_by_id=user.id, source_group_id=source_group_id)
    db.add(e)
    db.flush()
    if wht > 0:
        e.wht_cert_no = next_wht_cert_number(db, (paid_date or expense_date).year)
    if receipt_inbox_id:
        item = db.get(m.ReceiptInbox, receipt_inbox_id)
        if item:
            item.status, item.expense_id = "reviewed", e.id
            if not e.receipt_path:
                e.receipt_path = item.path
    audit(db, user, "add_expense", "expense", e.id, f"{vendor} {total}", source)
    return e


def next_wht_cert_number(db: Session, year: int) -> str:
    counter = db.scalar(select(m.Counter).where(m.Counter.doc_type == "WHT", m.Counter.year == year))
    if counter is None:
        counter = m.Counter(doc_type="WHT", year=year, last=0)
        db.add(counter)
    counter.last += 1
    db.flush()
    return f"WHT{year + 543}-{counter.last:04d}"


def review_expense(db: Session, user: m.User, e: m.Expense, claimable: bool | None = None, note: str = "",
                   category: str | None = None) -> None:
    require(user, "review_expense")
    ensure_open(db, e.expense_date)
    e.reviewed = True
    e.reviewed_by_id = user.id
    if claimable is not None:
        e.input_vat_claimable = claimable
    if category:
        e.category = category
    if note:
        e.accountant_note = note
    audit(db, user, "review_expense", "expense", e.id, note)


def add_other_income(db: Session, user: m.User, income_date: dt.date, source_name: str, amount, description: str = "",
                     currency: str = "THB", original_amount=None, wht_amount=ZERO, fx_rate=None, fx_source: str = "",
                     vat_treatment: str = "out") -> m.OtherIncome:
    """Platform payouts, interest, etc. For foreign currency give original_amount and the BOT rate of the day."""
    require(user, "record_payment")
    ensure_open(db, income_date)
    if currency != "THB" and original_amount is not None and fx_rate:
        amount = r2(D(original_amount) * D(fx_rate))
    amount = r2(amount)
    company = get_company(db)
    vat = ZERO
    if vat_treatment == "7" and vat_applies(company, income_date):
        amount, vat = r2(amount * 100 / (100 + company.vat_rate)), amount - r2(amount * 100 / (100 + company.vat_rate))
    oi = m.OtherIncome(income_date=income_date, source=source_name, description=description, amount=amount,
                       currency=currency, original_amount=original_amount, wht_amount=r2(wht_amount),
                       fx_rate=fx_rate, fx_source=fx_source, vat_treatment=vat_treatment, vat_amount=vat,
                       created_by_id=user.id)
    db.add(oi)
    db.flush()
    audit(db, user, "add_other_income", "other_income", oi.id, f"{source_name} {amount}")
    return oi


# ---------------------------------------------------------------------------
# Receipt inbox
def add_to_inbox(db: Session, user: m.User | None, path: str, kind: str = "receipt", original_name: str = "",
                 source: str = "web", personal: bool = False) -> m.ReceiptInbox:
    item = m.ReceiptInbox(path=path, kind=kind, original_name=original_name, source=source, personal=personal,
                          uploaded_by_id=user.id if user else None)
    db.add(item)
    db.flush()
    audit(db, user, "inbox_upload", "receipt_inbox", item.id, original_name or path, source)
    return item


# ---------------------------------------------------------------------------
# Owner's personal zone
def require_owner(user: m.User | None) -> None:
    if not user or user.role != m.OWNER or not user.active:
        raise PermissionDenied("personal")


def add_personal(db: Session, user: m.User, entry_date: dt.date, kind: str, amount, category: str = "",
                 note: str = "", tax_deductible: bool = False, receipt_path: str = "", wht_amount=ZERO) -> m.PersonalEntry:
    require_owner(user)
    if kind not in ("income", "expense"):
        raise BookError("bad_kind")
    amount = r2(amount)
    if amount <= 0:
        raise BookError("bad_amount")
    if category not in m.PERSONAL_CATEGORIES:
        category = "other_income" if kind == "income" else "other_expense"
    e = m.PersonalEntry(owner_id=user.id, entry_date=entry_date, kind=kind, category=category, amount=amount,
                        note=note, tax_deductible=tax_deductible, receipt_path=receipt_path, wht_amount=r2(wht_amount))
    db.add(e)
    db.flush()
    return e


# ---------------------------------------------------------------------------
# Payment schedules (deposits / instalments)
def set_schedule(db: Session, user: m.User, invoice: m.Document,
                 items: list[tuple[str, Decimal | None, Decimal | None, dt.date]]) -> list[m.Installment]:
    """items: (label, percent or None, gross amount or None, due date). Percent is of the invoice total.
    The last item absorbs rounding so the schedule always adds up to the invoice total."""
    require(user, "draft_doc")
    if invoice.doc_type != m.INV or invoice.status == "void":
        raise BookError("schedule_needs_invoice")
    if not items:
        raise BookError("no_lines")
    db.query(m.Installment).filter(m.Installment.invoice_id == invoice.id).delete()
    rows, running = [], ZERO
    for i, (label, pct, amount, due) in enumerate(items):
        if due is None:
            raise BookError("schedule_needs_dates")
        if i == len(items) - 1 and pct is not None:
            amt = invoice.total - running
        elif pct is not None:
            amt = r2(invoice.total * D(pct) / 100)
        else:
            amt = r2(amount)
        running += amt
        rows.append(m.Installment(invoice_id=invoice.id, seq=i + 1, label=label or f"#{i + 1}",
                                  percent=D(pct) if pct is not None else None, amount=amt, due_date=due))
    if abs(running - invoice.total) > Decimal("0.01"):
        raise BookError(f"schedule_total_mismatch:{running}/{invoice.total}")
    for r in rows:
        db.add(r)
    if rows:
        invoice.due_date = rows[-1].due_date
    db.flush()
    audit(db, user, "set_schedule", "document", invoice.id, "; ".join(f"{r.label} {r.amount} {r.due_date}" for r in rows))
    return rows


def schedule_status(db: Session, invoice: m.Document) -> list[dict]:
    """Each instalment with how much of it is paid. Payments fill instalments in date order.
    An invoice without a schedule is one instalment due on its due date."""
    rows = db.scalars(select(m.Installment).where(m.Installment.invoice_id == invoice.id)
                      .order_by(m.Installment.due_date, m.Installment.seq)).all()
    target = invoice.total + credit_total(db, invoice)
    if not rows:
        rows = [m.Installment(invoice_id=invoice.id, seq=1, label="", amount=target,
                              due_date=invoice.due_date or invoice.issue_date)]
    paid = documents_paid_gross(db, invoice)
    ratio = (invoice.net_expected / invoice.total) if invoice.total else Decimal(1)
    out = []
    for r in rows:
        covered = min(paid, r.amount)
        paid -= covered
        remaining = r.amount - covered
        status = "paid" if remaining <= Decimal("0.01") else ("partial" if covered > 0 else "due")
        out.append({"installment": r, "label": r.label, "due_date": r.due_date, "amount": r.amount,
                    "paid": covered, "remaining": remaining, "remaining_cash": r2(remaining * ratio),
                    "status": status})
    return out


def expected_inflows(db: Session, start: dt.date | None, end: dt.date) -> list[dict]:
    """Unpaid instalments / invoice balances due between start and end (start None = everything before end)."""
    out = []
    invs = db.scalars(select(m.Document).where(m.Document.doc_type == m.INV, m.Document.status == "issued")).all()
    for inv in invs:
        for row in schedule_status(db, inv):
            if row["remaining"] <= Decimal("0.01"):
                continue
            if (start is None or row["due_date"] >= start) and row["due_date"] <= end:
                out.append({**row, "invoice": inv, "client": inv.client})
    return sorted(out, key=lambda r: r["due_date"])
