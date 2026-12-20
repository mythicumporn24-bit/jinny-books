"""Database tables for the book."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import (Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

Money = Numeric(14, 2)


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


# Roles ---------------------------------------------------------------------
OWNER = "owner"
STAFF = "staff"
ACCOUNTANT = "accountant"
VIEWER = "viewer"
ROLES = [OWNER, STAFF, ACCOUNTANT, VIEWER]

# Document types --------------------------------------------------------------
QT = "QT"   # ใบเสนอราคา quotation
INV = "INV"  # ใบแจ้งหนี้/ใบวางบิล invoice / billing note
RC = "RC"   # ใบเสร็จรับเงิน/ใบกำกับภาษี receipt / tax invoice (receipt only when not VAT registered)
CN = "CN"   # ใบลดหนี้ credit note
DN = "DN"   # ใบเพิ่มหนี้ debit note
DOC_TYPES = [QT, INV, RC, CN, DN]

# Group purposes --------------------------------------------------------------
GROUP_PURPOSES = ["jobs", "accounting", "summary", "staff"]


class Company(Base):
    """Single row with the business's own details and tax settings."""
    __tablename__ = "company"
    id: Mapped[int] = mapped_column(primary_key=True)
    name_th: Mapped[str] = mapped_column(String(200), default="")
    name_en: Mapped[str] = mapped_column(String(200), default="")
    tax_id: Mapped[str] = mapped_column(String(13), default="")
    branch: Mapped[str] = mapped_column(String(5), default="00000")  # 00000 = head office
    address_th: Mapped[str] = mapped_column(Text, default="")
    address_en: Mapped[str] = mapped_column(Text, default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    entity_type: Mapped[str] = mapped_column(String(20), default="company")  # company | individual
    paid_up_capital: Mapped[Decimal] = mapped_column(Money, default=Decimal("1000000"))
    vat_registered: Mapped[bool] = mapped_column(Boolean, default=True)
    vat_effective_date: Mapped[dt.date | None] = mapped_column(Date, default=dt.date(2027, 1, 1))
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("7.00"))
    default_wht_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("2.00"))
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30)
    promptpay_id: Mapped[str] = mapped_column(String(20), default="")
    bank_details: Mapped[str] = mapped_column(Text, default="")
    fiscal_year_start_month: Mapped[int] = mapped_column(Integer, default=1)
    signer_name: Mapped[str] = mapped_column(String(200), default="")
    stamp_path: Mapped[str] = mapped_column(String(300), default="")
    logo_path: Mapped[str] = mapped_column(String(300), default="")
    max_seats: Mapped[int] = mapped_column(Integer, default=4)
    # The 8-day e-filing extension is granted by decree for a limited time; after this date
    # deadlines fall back to the paper dates unless the setting is moved.
    efile_extension_until: Mapped[dt.date | None] = mapped_column(Date, default=dt.date(2027, 1, 31))
    auto_issue_receipts: Mapped[bool] = mapped_column(Boolean, default=True)
    has_payroll: Mapped[bool] = mapped_column(Boolean, default=False)
    pays_foreign_services: Mapped[bool] = mapped_column(Boolean, default=True)  # Meta/Google ads, Canva...


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20), default=STAFF)
    link_code: Mapped[str | None] = mapped_column(String(12), nullable=True)
    lang: Mapped[str] = mapped_column(String(2), default="th")
    email: Mapped[str] = mapped_column(String(200), default="")
    # where private messages and reports go: line | telegram | discord | whatsapp | email
    preferred_channel: Mapped[str] = mapped_column(String(12), default="line")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)

    identities: Mapped[list["Identity"]] = relationship(back_populates="user", cascade="all, delete-orphan")

    def identity(self, channel: str) -> "Identity | None":
        return next((i for i in self.identities if i.channel == channel), None)

    @property
    def is_owner(self) -> bool:
        return self.role == OWNER


class Identity(Base):
    """A person's account on one messaging app (LINE user ID, Telegram chat ID, Discord user ID...)."""
    __tablename__ = "identities"
    __table_args__ = (UniqueConstraint("channel", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    channel: Mapped[str] = mapped_column(String(12))
    external_id: Mapped[str] = mapped_column(String(100))
    private_chat_id: Mapped[str] = mapped_column(String(100), default="")  # where to push 1:1 messages
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    user: Mapped[User] = relationship(back_populates="identities")


class ChatGroup(Base):
    __tablename__ = "chat_groups"
    __table_args__ = (UniqueConstraint("channel", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(12), default="line")
    external_id: Mapped[str] = mapped_column(String(100))
    purpose: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(100), default="")
    lang: Mapped[str] = mapped_column(String(2), default="th")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200), default="")
    tax_id: Mapped[str] = mapped_column(String(13), default="")
    branch: Mapped[str] = mapped_column(String(5), default="00000")
    address: Mapped[str] = mapped_column(Text, default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    contact_name: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    is_agency: Mapped[bool] = mapped_column(Boolean, default=False)
    is_individual: Mapped[bool] = mapped_column(Boolean, default=False)  # not VAT registered / a person
    uses_e_wht: Mapped[bool] = mapped_column(Boolean, default=False)  # pays via e-Withholding (no 50 ทวิ paper)
    wht_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    doc_lang: Mapped[str] = mapped_column(String(5), default="th")  # th | en | both
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class Job(Base):
    """A brand deal."""
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    agency_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    deliverables: Mapped[str] = mapped_column(Text, default="")
    posting_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    usage_rights: Mapped[str] = mapped_column(String(300), default="")
    exclusivity: Mapped[str] = mapped_column(String(300), default="")
    fee: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(20), default="confirmed")  # lead confirmed posted done cancelled
    is_barter: Mapped[bool] = mapped_column(Boolean, default=False)
    barter_value: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)

    client: Mapped[Client] = relationship(foreign_keys=[client_id])
    agency: Mapped[Client | None] = relationship(foreign_keys=[agency_id])


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    doc_type: Mapped[str] = mapped_column(String(3))
    number: Mapped[str | None] = mapped_column(String(30), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft issued void
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"), nullable=True)
    ref_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    issue_date: Mapped[dt.date] = mapped_column(Date)
    due_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    subtotal: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))
    vat_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    wht_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))
    wht_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    net_expected: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    lang: Mapped[str] = mapped_column(String(5), default="th")
    notes: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")  # for CN/DN and voids
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    confirmed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    source_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    issued_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    client: Mapped[Client] = relationship()
    job: Mapped[Job | None] = relationship()
    ref_document: Mapped["Document | None"] = relationship(remote_side=[id])
    lines: Mapped[list["DocumentLine"]] = relationship(back_populates="document", cascade="all, delete-orphan",
                                                        order_by="DocumentLine.position")
    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_id])
    confirmed_by: Mapped[User | None] = relationship(foreign_keys=[confirmed_by_id])

    @property
    def label(self) -> str:
        return self.number or f"DRAFT-{self.doc_type}-{self.id}"


class DocumentLine(Base):
    __tablename__ = "document_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("1"))
    unit_price: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    document: Mapped[Document] = relationship(back_populates="lines")


class Payment(Base):
    """Money received from a client against an invoice. Tracks the 50 ทวิ certificate."""
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    receipt_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    received_date: Mapped[dt.date] = mapped_column(Date)
    amount_received: Mapped[Decimal] = mapped_column(Money)  # cash that arrived
    wht_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))
    wht_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    method: Mapped[str] = mapped_column(String(30), default="transfer")
    bank_fee: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    slip_path: Mapped[str] = mapped_column(String(300), default="")
    # pending | received | not_required | e_wht_verify (check the e-Withholding record on the RD site)
    tawi50_status: Mapped[str] = mapped_column(String(15), default="not_required")
    tawi50_received_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    tawi50_path: Mapped[str] = mapped_column(String(300), default="")
    tawi50_last_reminded: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)

    client: Mapped[Client] = relationship()
    invoice: Mapped[Document | None] = relationship(foreign_keys=[invoice_id])
    receipt: Mapped[Document | None] = relationship(foreign_keys=[receipt_id])


EXPENSE_CATEGORIES = [
    "production", "freelancer", "equipment", "software", "travel", "props", "marketing",
    "office", "salary", "professional_fees", "bank_fees", "other",
]


class Expense(Base):
    __tablename__ = "expenses"
    id: Mapped[int] = mapped_column(primary_key=True)
    expense_date: Mapped[dt.date] = mapped_column(Date)
    vendor: Mapped[str] = mapped_column(String(200))
    vendor_tax_id: Mapped[str] = mapped_column(String(13), default="")
    vendor_branch: Mapped[str] = mapped_column(String(5), default="")
    tax_invoice_no: Mapped[str] = mapped_column(String(50), default="")
    category: Mapped[str] = mapped_column(String(30), default="other")
    description: Mapped[str] = mapped_column(Text, default="")
    amount_before_vat: Mapped[Decimal] = mapped_column(Money)
    vat_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(Money)
    input_vat_claimable: Mapped[bool] = mapped_column(Boolean, default=False)
    # Withholding we deduct when paying freelancers / suppliers
    wht_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))
    wht_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    payee_type: Mapped[str] = mapped_column(String(12), default="company")  # individual (ภ.ง.ด.3) | company (ภ.ง.ด.53)
    payee_address: Mapped[str] = mapped_column(Text, default="")
    income_type: Mapped[str] = mapped_column(String(10), default="40(2)")  # 40(2) fee, 40(8) other, 3 tredecim
    wht_condition: Mapped[int] = mapped_column(Integer, default=1)  # 1 withheld, 2 paid forever, 3 paid once
    wht_cert_no: Mapped[str] = mapped_column(String(30), default="")  # our 50 ทวิ number for this payee
    paid: Mapped[bool] = mapped_column(Boolean, default=True)
    paid_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    is_foreign_service: Mapped[bool] = mapped_column(Boolean, default=False)  # needs ภ.พ.36 self-assessed VAT
    receipt_path: Mapped[str] = mapped_column(String(300), default="")
    receipt_inbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"), nullable=True)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    accountant_note: Mapped[str] = mapped_column(Text, default="")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    source_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)

    job: Mapped[Job | None] = relationship()
    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_id])


class OtherIncome(Base):
    """Income without a sales document, e.g. platform payouts (TikTok, YouTube), interest."""
    __tablename__ = "other_income"
    id: Mapped[int] = mapped_column(primary_key=True)
    income_date: Mapped[dt.date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3), default="THB")
    original_amount: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    wht_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    fx_source: Mapped[str] = mapped_column(String(60), default="")  # e.g. BOT reference rate dd/mm/yyyy
    # 7 = Thai income with VAT, 0 = zero-rated export of services, exempt, out (outside VAT)
    vat_treatment: Mapped[str] = mapped_column(String(8), default="out")
    vat_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class Counter(Base):
    __tablename__ = "counters"
    __table_args__ = (UniqueConstraint("doc_type", "year"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    doc_type: Mapped[str] = mapped_column(String(3))
    year: Mapped[int] = mapped_column(Integer)
    last: Mapped[int] = mapped_column(Integer, default=0)


class MonthLock(Base):
    __tablename__ = "month_locks"
    __table_args__ = (UniqueConstraint("year", "month"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    locked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    locked_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(50))
    entity: Mapped[str] = mapped_column(String(30), default="")
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(80), default="web")

    user: Mapped[User | None] = relationship()


class PendingUpload(Base):
    """An image sent in LINE, waiting for someone to say what it is (slip, receipt, 50 ทวิ)."""
    __tablename__ = "pending_uploads"
    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(String(300))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    source_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ai_guess: Mapped[str] = mapped_column(Text, default="")
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class ReceiptInbox(Base):
    """Every receipt / bill photo or PDF the team sends in, kept for 5+ years.
    status: new -> reviewed (turned into an expense or marked personal/ignored)."""
    __tablename__ = "receipt_inbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(String(300))
    original_name: Mapped[str] = mapped_column(String(200), default="")
    kind: Mapped[str] = mapped_column(String(15), default="receipt")  # receipt slip tawi50 other
    status: Mapped[str] = mapped_column(String(12), default="new")  # new reviewed ignored
    expense_id: Mapped[int | None] = mapped_column(ForeignKey("expenses.id"), nullable=True)
    personal: Mapped[bool] = mapped_column(Boolean, default=False)
    extracted: Mapped[str] = mapped_column(Text, default="")  # JSON from the Claude add-on
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    source: Mapped[str] = mapped_column(String(80), default="web")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)

    uploaded_by: Mapped[User | None] = relationship()


PERSONAL_CATEGORIES = [
    "salary_from_company", "dividend", "personal_brand", "investment", "other_income",
    "food", "home", "transport", "shopping", "health", "insurance", "family", "travel", "tax", "savings",
    "other_expense",
]


class PersonalEntry(Base):
    """The owner's private money. Never mixed into the company book; only the owner can see it."""
    __tablename__ = "personal_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    entry_date: Mapped[dt.date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(8))  # income | expense
    category: Mapped[str] = mapped_column(String(30), default="other_expense")
    amount: Mapped[Decimal] = mapped_column(Money)
    note: Mapped[str] = mapped_column(Text, default="")
    tax_deductible: Mapped[bool] = mapped_column(Boolean, default=False)  # e.g. insurance, RMF/SSF, donations
    wht_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    receipt_path: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class RecurringInvoice(Base):
    """Monthly retainers: a draft invoice is created on day_of_month each month."""
    __tablename__ = "recurring_invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    description: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Money)
    day_of_month: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    client: Mapped[Client] = relationship()


class Installment(Base):
    """Payment schedule on an invoice, e.g. 50% deposit now and 50% by a set date."""
    __tablename__ = "installments"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    seq: Mapped[int] = mapped_column(Integer, default=1)
    label: Mapped[str] = mapped_column(String(100), default="")
    percent: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Money)  # gross incl. VAT, before withholding
    due_date: Mapped[dt.date] = mapped_column(Date)
    invoice: Mapped[Document] = relationship()
