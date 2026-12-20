"""Thai business documents as PDF (WeasyPrint, Sarabun font)."""
from __future__ import annotations

import base64
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy.orm import Session

from . import models as m
from . import services as svc
from .config import BASE_DIR, settings
from .money import bahttext, en_date, english_baht_words, fmt, thai_date

TEMPLATES = BASE_DIR / "app" / "templates"
FONTS = BASE_DIR / "app" / "static" / "fonts"

_env = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=select_autoescape(["html"]))
_env.filters["money"] = fmt

TITLES = {
    m.QT: ("ใบเสนอราคา", "Quotation"),
    m.INV: ("ใบแจ้งหนี้ / ใบวางบิล", "Invoice / Billing Note"),
    m.RC: ("ใบเสร็จรับเงิน / ใบกำกับภาษี", "Receipt / Tax Invoice"),
    m.CN: ("ใบลดหนี้ / ใบกำกับภาษี", "Credit Note / Tax Invoice"),
    m.DN: ("ใบเพิ่มหนี้ / ใบกำกับภาษี", "Debit Note / Tax Invoice"),
}
TITLES_NO_VAT = {
    m.RC: ("ใบเสร็จรับเงิน", "Receipt"),
    m.CN: ("ใบลดหนี้", "Credit Note"),
    m.DN: ("ใบเพิ่มหนี้", "Debit Note"),
}


def _file_uri(path: str) -> str | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_absolute():
        p = settings.files_dir / p
    if not p.exists():
        return None
    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()


def branch_label(branch: str, lang: str) -> str:
    if not branch or branch == "00000":
        return "สำนักงานใหญ่" if lang == "th" else "Head office"
    return (f"สาขาที่ {branch}" if lang == "th" else f"Branch {branch}")


def render_html(db: Session, doc: m.Document, copies: tuple[str, ...] = ("original", "copy")) -> str:
    company = svc.get_company(db)
    lang = doc.lang if doc.lang in ("th", "en", "both") else "th"
    has_vat = doc.vat_rate > 0
    title = (TITLES if has_vat or doc.doc_type in (m.QT, m.INV) else TITLES_NO_VAT).get(doc.doc_type, TITLES[doc.doc_type])
    if doc.doc_type == m.INV and not has_vat:
        title = TITLES[m.INV]
    ref = doc.ref_document
    qr = None
    if doc.doc_type == m.INV and company.promptpay_id and doc.status != "void":
        try:
            from .promptpay import qr_data_uri
            qr = qr_data_uri(company.promptpay_id, doc.net_expected)
        except ValueError:
            qr = None
    # For credit / debit notes: original value, correct value, difference
    cn_dn = None
    if doc.doc_type in (m.CN, m.DN) and ref:
        diff = doc.subtotal
        correct = ref.subtotal - diff if doc.doc_type == m.CN else ref.subtotal + diff
        cn_dn = {"original": ref.subtotal, "correct": correct, "difference": diff}
    tpl = _env.get_template("document.html")
    return tpl.render(
        doc=doc, company=company, client=doc.client, lang=lang, title=title, has_vat=has_vat,
        ref=ref, qr=qr, cn_dn=cn_dn, copies=copies,
        words_th=bahttext(doc.total), words_en=english_baht_words(doc.total),
        issue_th=thai_date(doc.issue_date), issue_en=en_date(doc.issue_date),
        due_th=thai_date(doc.due_date), due_en=en_date(doc.due_date),
        ref_date_th=thai_date(ref.issue_date) if ref else "", ref_date_en=en_date(ref.issue_date) if ref else "",
        company_branch_th=branch_label(company.branch, "th"), company_branch_en=branch_label(company.branch, "en"),
        client_branch_th=branch_label(doc.client.branch, "th"), client_branch_en=branch_label(doc.client.branch, "en"),
        stamp=_file_uri(company.stamp_path), logo=_file_uri(company.logo_path),
        font_regular=(FONTS / "Sarabun-Regular.ttf").as_uri(), font_bold=(FONTS / "Sarabun-Bold.ttf").as_uri(),
    )


def render_pdf(db: Session, doc: m.Document, copies: tuple[str, ...] | None = None) -> bytes:
    from weasyprint import HTML

    if copies is None:
        copies = ("original",) if doc.status == "draft" or doc.doc_type == m.QT else ("original", "copy")
    html = render_html(db, doc, copies)
    return HTML(string=html, base_url=str(BASE_DIR)).write_pdf()


def pdf_filename(doc: m.Document) -> str:
    return f"{doc.label}.pdf"
