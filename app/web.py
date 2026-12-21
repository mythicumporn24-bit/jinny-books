"""Web dashboard: every page, bilingual, role-aware. Business actions go through services.*"""
from __future__ import annotations

import calendar
import datetime as dt
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeSerializer
from markupsafe import Markup, escape
from sqlalchemy import func, select

from . import models as m
from . import pdf, receipt_reader, reports, services, tax, web_links
from .config import BASE_DIR, settings
from .db import SessionLocal
from .money import ZERO

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))
COOKIE = "nb_session"


def _ser():
    return URLSafeSerializer(settings.secret_key, salt="session")


def T(th: str, en: str, lang: str) -> str:
    return th if lang == "th" else en


def baht(v) -> str:
    v = Decimal(v or 0)
    return f"฿{v:,.2f}"


def D(v, default=None):
    if v is None or str(v).strip() == "":
        return default
    try:
        return Decimal(str(v).replace(",", ""))
    except InvalidOperation:
        raise services.BookError("bad_number")


def date_or(v, default=None):
    try:
        return dt.date.fromisoformat(v) if v else default
    except ValueError:
        return default


class NotFound(Exception):
    pass


def current_user(request: Request, db):
    raw = request.cookies.get(COOKIE)
    if not raw:
        return None
    try:
        uid = int(_ser().loads(raw))
    except (BadSignature, ValueError, TypeError):
        return None
    u = db.get(m.User, uid)
    return u if u and u.active else None


NAV = [  # href, th, en, key, test
    ("/", "ภาพรวม", "Overview", "home", lambda u: True),
    ("/documents", "เอกสาร", "Documents", "documents", lambda u: True),
    ("/expenses", "ค่าใช้จ่าย", "Expenses", "expenses", lambda u: True),
    ("/inbox", "กล่องใบเสร็จ", "Receipts", "inbox", lambda u: True),
    ("/tawi50", "50 ทวิ", "50 Tawi", "tawi50", lambda u: True),
    ("/jobs", "งาน", "Jobs", "jobs", lambda u: True),
    ("/income", "รายรับ", "Income", "income", lambda u: True),
    ("/cash", "เงินเข้าเดือนนี้", "Cash this month", "cash", lambda u: services.can(u, "view_finance")),
    ("/year", "ภาพรวมทั้งปี", "Year rundown", "year", lambda u: services.can(u, "view_finance")),
    ("/profit", "กำไรขาดทุน", "Profit & loss", "profit", lambda u: services.can(u, "view_finance")),
    ("/tax", "ภาษี", "Tax", "tax", lambda u: services.can(u, "view_finance")),
    ("/reports", "รายงาน", "Reports", "reports", lambda u: services.can(u, "export")),
    ("/clients", "ลูกค้า", "Clients", "clients", lambda u: True),
    ("/personal", "บัญชีส่วนตัว", "Personal", "personal", lambda u: u.role == m.OWNER),
    ("/team", "ทีมและตั้งค่า", "Team & settings", "team", lambda u: u.role == m.OWNER),
]


def flash(request: Request, cat: str, msg: str):
    request.state.flashes = getattr(request.state, "flashes", []) + [(cat, msg)]


def render(request, db, user, title, blocks, active="home", status=200):
    lang = user.lang if user else "th"
    company = services.get_company(db)
    cname = (company.name_th if lang == "th" else company.name_en) or company.name_th or company.name_en or "Books"
    nav = [(h, T(th, en, lang), k) for h, th, en, k, ok in NAV if user and ok(user)]
    flashes = list(getattr(request.state, "flashes", []))
    msg = request.query_params.get("msg")
    if msg:
        flashes.append((request.query_params.get("cat", "ok"), msg))
    return templates.TemplateResponse(request, "pages/page.html", {
        "user": user, "lang": lang, "title": title, "blocks": blocks, "active": active, "nav": nav,
        "company_name": cname, "app_name": "Books",
        "bot_name": settings.bot_name_th if lang == "th" else settings.bot_name_en,
        "flashes": flashes, "T": lambda th, en: T(th, en, lang)}, status_code=status)


def back(url: str, msg: str = "", err: bool = False):
    from urllib.parse import quote
    sep = "&" if "?" in url else "?"
    return RedirectResponse(url + (f"{sep}msg={quote(msg)}" + ("&cat=err" if err else "") if msg else ""), 303)


def err_text(e: Exception, lang: str) -> str:
    if isinstance(e, services.PermissionDenied):
        return T("คุณไม่มีสิทธิ์ทำรายการนี้", "You don't have permission to do this", lang)
    from .i18n import t
    return T("ทำรายการไม่ได้: ", "Could not do that: ", lang) + t(str(e), lang)


def save_upload(upload, sub: str) -> str:
    if upload is None or not getattr(upload, "filename", ""):
        return ""
    ext = Path(upload.filename).suffix.lower()[:8]
    rel = f"{sub}/{dt.date.today():%Y-%m}/{uuid.uuid4().hex}{ext}"
    dest = settings.files_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(upload.file.read())
    return rel


def link(href, text):
    return Markup(f'<a href="{escape(href)}">{escape(text)}</a>')


def postbtn(action, text, extra=""):
    return Markup(f'<form class="inline" method="post" action="{escape(action)}">{extra}<button class="btn">{escape(text)}</button></form>')


def doc_state(db, d: m.Document) -> str:
    if d.status in ("draft", "void"):
        return d.status
    if d.doc_type == m.INV:
        bal = services.invoice_balance(db, d)
        if bal <= 0:
            return "paid"
        if d.due_date and d.due_date < dt.date.today():
            return "overdue"
        if bal < d.net_expected:
            return "partial"
    return "issued"


STATE_LABEL = {"draft": ("ร่าง", "Draft"), "issued": ("ออกแล้ว", "Issued"), "partial": ("ชำระบางส่วน", "Partially paid"),
               "paid": ("ชำระแล้ว", "Paid"), "overdue": ("เกินกำหนด", "Overdue"), "void": ("ยกเลิก", "Void")}
DOC_LABEL = {m.QT: ("ใบเสนอราคา", "Quotation"), m.INV: ("ใบแจ้งหนี้", "Invoice"), m.RC: ("ใบเสร็จ/ใบกำกับภาษี", "Receipt / tax invoice"),
             m.CN: ("ใบลดหนี้", "Credit note"), m.DN: ("ใบเพิ่มหนี้", "Debit note")}


def pill(state, lang):
    th, en = STATE_LABEL[state]
    return Markup(f'<span class="pill {state}">{T(th, en, lang)}</span>')


# ---------------------------------------------------------------- page plumbing
def page(fn):
    """Decorator: opens db, requires login, catches errors."""
    import functools
    import inspect

    @functools.wraps(fn)
    async def wrapper(request: Request, **kw):
        db = SessionLocal()
        try:
            user = current_user(request, db)
            if user is None:
                return RedirectResponse("/welcome?next=" + request.url.path, 303)
            form = await request.form() if request.method == "POST" else {}
            try:
                res = fn(request, db, user, form, **kw)
                db.commit()
                return res
            except NotFound:
                db.rollback()
                return render(request, db, user, "404", [{"k": "h", "text": T("ไม่พบหน้านี้", "Not found", user.lang)}], status=404)
            except (services.PermissionDenied, services.BookError) as e:
                db.rollback()
                ref = request.headers.get("referer") or request.url.path
                if request.method == "POST":
                    return back(ref.split("?")[0], err_text(e, user.lang), True)
                return render(request, db, user, "403", [{"k": "h", "text": err_text(e, user.lang)}], status=403)
        finally:
            db.close()
    wrapper.__signature__ = inspect.Signature(
        [inspect.Parameter("request", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=Request)] +
        [p for n, p in inspect.signature(fn).parameters.items() if n not in ("request", "db", "user", "form")])
    return wrapper


def need(user, action):
    services.require(user, action)


def owner_only(user):
    if user.role != m.OWNER:
        raise NotFound()


# ---------------------------------------------------------------- auth
@router.get("/welcome", response_class=HTMLResponse)
def welcome(request: Request):
    db = SessionLocal()
    try:
        return render(request, db, None, "Books", [{"k": "html", "html": Markup(
            f'<div class="card form"><p>ยินดีต้อนรับ! พิมพ์ <b>/login</b> ในแชทกับ{escape(settings.bot_name_th)} เพื่อรับลิงก์เข้าระบบ</p>'
            f'<p>Welcome! Type <b>/login</b> to {escape(settings.bot_name_en)} in chat to get a sign-in link.</p></div>')}])
    finally:
        db.close()


@router.get("/login/{token}")
def login(request: Request, token: str, next: str = "/"):
    uid = web_links.read_login_token(token)
    if not uid:
        return RedirectResponse("/welcome", 303)
    if not next.startswith("/") or next.startswith("//"):
        next = "/"
    r = RedirectResponse(next, 303)
    r.set_cookie(COOKIE, _ser().dumps(uid), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30,
                 secure=settings.base_url.startswith("https"))
    return r


@router.get("/logout")
def logout():
    r = RedirectResponse("/welcome", 303)
    r.delete_cookie(COOKIE)
    return r


@router.post("/lang")
@page
def toggle_lang(request, db, user, form):
    user.lang = "en" if user.lang == "th" else "th"
    return back(request.headers.get("referer") or "/")


def _setup_ok(db, token):
    return bool(settings.owner_setup_token) and token == settings.owner_setup_token and not db.scalar(
        select(m.User).where(m.User.role == m.OWNER))


COMPANY_FIELDS = [("name_th", "ชื่อบริษัท (ไทย)", "Company name (Thai)"), ("name_en", "ชื่อบริษัท (อังกฤษ)", "Company name (English)"),
                  ("tax_id", "เลขประจำตัวผู้เสียภาษี", "Tax ID"), ("branch", "สาขา (00000=สำนักงานใหญ่)", "Branch (00000=HQ)"),
                  ("address_th", "ที่อยู่ (ไทย)", "Address (Thai)"), ("address_en", "ที่อยู่ (อังกฤษ)", "Address (English)"),
                  ("phone", "โทรศัพท์", "Phone"), ("email", "อีเมล", "Email"), ("promptpay_id", "พร้อมเพย์", "PromptPay ID"),
                  ("bank_details", "บัญชีธนาคาร", "Bank details"), ("signer_name", "ผู้มีอำนาจลงนาม", "Signer name")]


@router.get("/setup/{token}", response_class=HTMLResponse)
@router.post("/setup/{token}", response_class=HTMLResponse)
async def setup(request: Request, token: str):
    db = SessionLocal()
    try:
        if not _setup_ok(db, token):
            return HTMLResponse("Not found", 404)
        if request.method == "POST":
            form = await request.form()
            company = services.get_company(db)
            for f, _, _ in COMPANY_FIELDS:
                if form.get(f) is not None:
                    setattr(company, f, str(form.get(f)).strip())
            owner = services.add_user(db, None, form.get("owner_name") or "Owner", "owner", lang="en")
            db.commit()
            return render(request, db, None, "Setup complete", [{"k": "html", "html": Markup(
                f'<div class="card form"><h2>Your link code: <b id="code">{escape(owner.link_code)}</b></h2>'
                f'<p>Add the bot as a friend, then type <b>/link {escape(owner.link_code)}</b> in chat. '
                f'Then type <b>/login</b> to open this dashboard.</p><p>เพิ่มบอทเป็นเพื่อน แล้วพิมพ์ <b>/link {escape(owner.link_code)}</b></p></div>')}])
        fields = [{"name": f, "label": f"{th} / {en}"} for f, th, en in COMPANY_FIELDS] + [
            {"name": "owner_name", "label": "ชื่อเจ้าของ / Owner name"}]
        return render(request, db, None, "First-time setup", [{"k": "form", "action": f"/setup/{token}", "fields": fields,
                                                                "submit": "Create / สร้าง"}])
    finally:
        db.close()


@router.get("/d/{token}")
def pdf_download(token: str):
    doc_id = web_links.read_pdf_token(token)
    db = SessionLocal()
    try:
        doc = db.get(m.Document, doc_id) if doc_id else None
        if doc is None:
            return Response("Not found", 404)
        return Response(pdf.render_pdf(db, doc), media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{pdf.pdf_filename(doc)}"'})
    finally:
        db.close()


@router.get("/files/{path:path}")
@page
def files(request, db, user, form, path: str):
    root = settings.files_dir.resolve()
    p = (root / path).resolve()
    if root not in p.parents or not p.is_file():
        raise NotFound()
    rel = str(p.relative_to(root))
    item = db.scalar(select(m.ReceiptInbox).where(m.ReceiptInbox.path == rel))
    if (item and item.personal or rel.startswith("personal/")) and user.role != m.OWNER:
        raise NotFound()
    return FileResponse(p)


# ---------------------------------------------------------------- overview
def svg_chart(series, lang):
    w, h, pad = 720, 220, 30
    mx = max([max(s.revenue, s.expenses) for _, s in series] + [Decimal(1)])
    bw = (w - pad) / len(series)
    out = [f'<svg viewBox="0 0 {w} {h + 20}" width="100%" role="img">']
    pts = []
    for i, (label, s) in enumerate(series):
        x = pad + i * bw
        for j, (v, c) in enumerate(((s.revenue, "#1E5EFF"), (s.expenses, "#DC2626"))):
            bh = float(v / mx) * (h - 10) if v > 0 else 0
            out.append(f'<rect x="{x + 4 + j * bw * 0.4:.1f}" y="{h - bh:.1f}" width="{bw * 0.38:.1f}" height="{bh:.1f}" fill="{c}" rx="2"><title>{baht(v)}</title></rect>')
        p = s.profit
        py = h - float(max(p, 0) / mx) * (h - 10)
        pts.append(f"{x + bw / 2:.1f},{py:.1f}")
        out.append(f'<text x="{x + bw / 2:.1f}" y="{h + 15}" font-size="11" text-anchor="middle" fill="#6B7280">{escape(label)}</text>')
    out.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="#16A34A" stroke-width="2"/></svg>')
    legend = T("น้ำเงิน=รายได้ · แดง=ค่าใช้จ่าย · เขียว=กำไร", "Blue = revenue · Red = expenses · Green = profit", lang)
    return Markup('<div class="card form">' + "".join(out) + f'<p class="muted">{legend}</p></div>')


def month_start(d, back_n=0):
    y, mo = d.year, d.month - back_n
    while mo <= 0:
        mo += 12
        y -= 1
    return dt.date(y, mo, 1), dt.date(y, mo, calendar.monthrange(y, mo)[1])


@router.get("/", response_class=HTMLResponse)
@page
def overview(request, db, user, form):
    lang = user.lang
    today = dt.date.today()
    company = services.get_company(db)
    blocks = [{"k": "links", "items": [("/documents/new?type=QT", T("+ ใบเสนอราคา", "+ Quotation", lang)),
                                       ("/documents/new?type=INV", T("+ ใบแจ้งหนี้", "+ Invoice", lang)),
                                       ("/expenses#new", T("+ ค่าใช้จ่าย", "+ Expense", lang)),
                                       ("/inbox", T("อัปโหลดใบเสร็จ", "Upload receipt", lang))]}]
    missing = services.missing_tawi50(db)
    drafts = db.scalars(select(m.Document).where(m.Document.status == "draft").order_by(m.Document.id.desc())).all()
    aging = reports.aging(db, today)
    if services.can(user, "view_finance"):
        s0, e0 = month_start(today)
        s1, e1 = month_start(today, 1)
        cur, prev = reports.summarize(db, s0, e0), reports.summarize(db, s1, e1)
        ytd = reports.summarize(db, dt.date(today.year, 1, 1), today)
        owed = sum((a["balance"] for a in aging), ZERO)
        overdue = sum((a["balance"] for a in aging if a["days_overdue"] > 0), ZERO)
        blocks.append({"k": "kpis", "items": [
            (T("รายได้เดือนนี้", "Revenue this month", lang), baht(cur.revenue), "inc"),
            (T("รายได้เดือนก่อน", "Revenue last month", lang), baht(prev.revenue), ""),
            (T("ค่าใช้จ่ายเดือนนี้", "Expenses this month", lang), baht(cur.expenses), "exp"),
            (T("กำไรสุทธิเดือนนี้", "Net profit this month", lang), baht(cur.profit), "inc" if cur.profit >= 0 else "exp"),
            (T("กำไรสุทธิทั้งปี", "Net profit YTD", lang), baht(ytd.profit), ""),
            (T("ลูกค้าค้างชำระ", "Owed to you", lang), baht(owed), ""),
            (T("เกินกำหนด", "Overdue", lang), baht(overdue), "warn" if overdue else ""),
            (T("VAT ต้องชำระเดือนนี้", "VAT to pay this month", lang), baht(cur.vat_payable), ""),
            (T("50 ทวิ ที่ยังไม่ได้รับ", "50 Tawi missing", lang),
             f"{len(missing)} · {baht(sum((p.wht_amount for p in missing), ZERO))}", "warn" if missing else ""),
        ]})
        series = []
        for i in range(11, -1, -1):
            s, e = month_start(today, i)
            series.append((f"{s.month}/{str(s.year)[2:]}", reports.summarize(db, s, e)))
        blocks += [{"k": "h", "text": T("รายได้และค่าใช้จ่าย 12 เดือน", "Revenue vs expenses, last 12 months", lang)},
                   {"k": "html", "html": svg_chart(series, lang)}]
    tasks = []
    for d in drafts[:10]:
        tasks.append([T("ร่างรอยืนยัน", "Draft to confirm", lang), link(f"/documents/{d.id}", f"{d.doc_type} · {d.client.name}"), baht(d.total)])
    for a in aging:
        if a["days_overdue"] > 0:
            inv = a["invoice"]
            tasks.append([T("เกินกำหนด", "Overdue", lang), link(f"/documents/{inv.id}", f"{inv.number} · {inv.client.name}"), baht(a["balance"])])
    for p in missing[:10]:
        tasks.append([T("ตามขอ 50 ทวิ", "Chase 50 Tawi", lang), link("/tawi50", p.client.name), baht(p.wht_amount)])
    n_inbox = db.scalar(select(func.count(m.ReceiptInbox.id)).where(m.ReceiptInbox.status == "new", m.ReceiptInbox.personal.is_(False)))
    if n_inbox:
        tasks.append([T("ใบเสร็จใหม่ในกล่อง", "New receipts in inbox", lang), link("/inbox", str(n_inbox)), ""])
    if services.can(user, "view_finance"):
        has_wht = bool(db.scalar(select(func.count(m.Expense.id)).where(m.Expense.wht_amount > 0)))
        for dl in tax.upcoming_deadlines(today, company, has_wht):
            tasks.append([T("กำหนดยื่นภาษี", "Tax deadline", lang), f"{dl.form} · {T(dl.label_th, dl.label_en, lang)} ({dl.period})",
                          f"{dl.efile_due:%d/%m/%Y}"])
    else:
        jobs = db.scalars(select(m.Job).where(m.Job.posting_date >= today, m.Job.posting_date <= today + dt.timedelta(days=14))
                          .order_by(m.Job.posting_date)).all()
        blocks += [{"k": "h", "text": T("งานที่จะโพสต์เร็วๆ นี้", "Jobs posting soon", lang)},
                   {"k": "table", "head": [T("วันที่", "Date", lang), T("งาน", "Job", lang), T("ลูกค้า", "Client", lang)],
                    "rows": [[f"{j.posting_date:%d/%m}", j.title, j.client.name] for j in jobs]}]
    blocks += [{"k": "h", "text": T("ต้องดำเนินการ", "Needs attention", lang)},
               {"k": "table", "head": [T("เรื่อง", "Task", lang), T("รายการ", "Item", lang), T("จำนวน", "Amount", lang)], "rows": tasks}]
    return render(request, db, user, T("ภาพรวม", "Overview", lang), blocks, "home")


# ---------------------------------------------------------------- clients
def client_opts(db, blank=False):
    opts = [("", "—")] if blank else []
    return opts + [(c.id, c.name) for c in db.scalars(select(m.Client).order_by(m.Client.name))]


def client_fields(lang, c=None):
    g = (lambda a, d="": getattr(c, a) if c is not None and getattr(c, a) is not None else d)
    return [
        {"name": "name", "label": T("ชื่อ", "Name", lang), "value": g("name")},
        {"name": "name_en", "label": T("ชื่ออังกฤษ", "English name", lang), "value": g("name_en")},
        {"name": "tax_id", "label": T("เลขผู้เสียภาษี", "Tax ID", lang), "value": g("tax_id")},
        {"name": "branch", "label": T("สาขา", "Branch", lang), "value": g("branch", "00000")},
        {"name": "address", "label": T("ที่อยู่", "Address", lang), "type": "textarea", "value": g("address")},
        {"name": "email", "label": T("อีเมล", "Email", lang), "value": g("email")},
        {"name": "contact_name", "label": T("ผู้ติดต่อ", "Contact", lang), "value": g("contact_name")},
        {"name": "phone", "label": T("โทร", "Phone", lang), "value": g("phone")},
        {"name": "wht_rate", "label": T("หัก ณ ที่จ่าย %", "WHT %", lang), "type": "number", "value": g("wht_rate")},
        {"name": "doc_lang", "label": T("ภาษาเอกสาร", "Document language", lang), "type": "select", "value": g("doc_lang", "th"),
         "options": [("th", "ไทย"), ("en", "English"), ("both", "ไทย+English")]},
        {"name": "is_agency", "label": T("เป็นเอเจนซี่", "Agency", lang), "type": "checkbox", "value": g("is_agency", False)},
        {"name": "is_individual", "label": T("บุคคลธรรมดา", "Individual", lang), "type": "checkbox", "value": g("is_individual", False)},
        {"name": "uses_e_wht", "label": T("ใช้ e-Withholding", "Uses e-WHT", lang), "type": "checkbox", "value": g("uses_e_wht", False)},
    ]


def client_kwargs(form):
    return dict(name_en=form.get("name_en", ""), tax_id=form.get("tax_id", ""), branch=form.get("branch") or "00000",
                address=form.get("address", ""), email=form.get("email", ""), contact_name=form.get("contact_name", ""),
                phone=form.get("phone", ""), wht_rate=D(form.get("wht_rate")), doc_lang=form.get("doc_lang", "th"),
                is_agency=bool(form.get("is_agency")), is_individual=bool(form.get("is_individual")),
                uses_e_wht=bool(form.get("uses_e_wht")))


@router.get("/clients", response_class=HTMLResponse)
@router.post("/clients", response_class=HTMLResponse)
@page
def clients(request, db, user, form):
    lang = user.lang
    if request.method == "POST":
        c = services.upsert_client(db, user, form.get("name", "").strip(), **client_kwargs(form))
        return back("/clients", T("บันทึกแล้ว", "Saved", lang) + f": {c.name}")
    rows = [[link(f"/clients/{c.id}", c.name), c.tax_id, c.contact_name, T("เอเจนซี่", "Agency", lang) if c.is_agency else ""]
            for c in db.scalars(select(m.Client).order_by(m.Client.name))]
    return render(request, db, user, T("ลูกค้า", "Clients", lang), [
        {"k": "table", "head": [T("ชื่อ", "Name", lang), T("เลขผู้เสียภาษี", "Tax ID", lang), T("ผู้ติดต่อ", "Contact", lang), ""], "rows": rows},
        {"k": "form", "action": "/clients", "title": T("เพิ่มลูกค้า", "Add client", lang), "fields": client_fields(lang),
         "submit": T("บันทึก", "Save", lang)}], "clients")


@router.get("/clients/{cid}", response_class=HTMLResponse)
@router.post("/clients/{cid}", response_class=HTMLResponse)
@page
def client_edit(request, db, user, form, cid: int):
    c = db.get(m.Client, cid) or (_ for _ in ()).throw(NotFound())
    lang = user.lang
    if request.method == "POST":
        services.require(user, "manage_clients")
        kw = client_kwargs(form)
        c.name = form.get("name") or c.name
        for k, v in kw.items():
            setattr(c, k, v)
        services.audit(db, user, "edit_client", "client", c.id)
        return back(f"/clients/{cid}", T("บันทึกแล้ว", "Saved", lang))
    docs = db.scalars(select(m.Document).where(m.Document.client_id == cid).order_by(m.Document.id.desc())).all()
    return render(request, db, user, c.name, [
        {"k": "form", "action": f"/clients/{cid}", "fields": client_fields(lang, c), "submit": T("บันทึก", "Save", lang)},
        {"k": "table", "head": [T("เลขที่", "No.", lang), T("ประเภท", "Type", lang), T("สถานะ", "Status", lang), T("ยอด", "Total", lang)],
         "rows": [[link(f"/documents/{d.id}", d.number or T("ร่าง", "Draft", lang)), d.doc_type, pill(doc_state(db, d), lang), baht(d.total)] for d in docs]}],
        "clients")


# ---------------------------------------------------------------- jobs
JOB_STATUSES = ["lead", "confirmed", "posted", "done", "cancelled"]


def job_fields(db, lang, j=None):
    g = (lambda a, d="": getattr(j, a) if j is not None and getattr(j, a) is not None else d)
    return [
        {"name": "client_id", "label": T("ลูกค้า (แบรนด์)", "Client (brand)", lang), "type": "select", "options": client_opts(db), "value": g("client_id")},
        {"name": "agency_id", "label": T("เอเจนซี่", "Agency", lang), "type": "select", "options": client_opts(db, True), "value": g("agency_id")},
        {"name": "title", "label": T("ชื่องาน", "Title", lang), "value": g("title")},
        {"name": "deliverables", "label": T("ชิ้นงาน", "Deliverables", lang), "type": "textarea", "value": g("deliverables")},
        {"name": "posting_date", "label": T("วันโพสต์", "Posting date", lang), "type": "date", "value": g("posting_date")},
        {"name": "usage_rights", "label": T("สิทธิ์การใช้งาน", "Usage rights", lang), "value": g("usage_rights")},
        {"name": "exclusivity", "label": T("เงื่อนไขผูกขาด", "Exclusivity", lang), "value": g("exclusivity")},
        {"name": "fee", "label": T("ค่าจ้าง (ก่อน VAT)", "Fee (before VAT)", lang), "type": "number", "value": g("fee")},
        {"name": "is_barter", "label": T("แลกสินค้า", "Barter", lang), "type": "checkbox", "value": g("is_barter", False)},
        {"name": "barter_value", "label": T("มูลค่าสินค้า", "Barter value", lang), "type": "number", "value": g("barter_value")},
        {"name": "status", "label": T("สถานะ", "Status", lang), "type": "select", "value": g("status", "confirmed"),
         "options": [(s, s) for s in JOB_STATUSES]},
    ]


def apply_job(db, user, j, form):
    services.require(user, "manage_jobs")
    j.client_id = int(form["client_id"])
    j.agency_id = int(form["agency_id"]) if form.get("agency_id") else None
    j.title = form.get("title", "").strip() or "-"
    j.deliverables = form.get("deliverables", "")
    j.posting_date = date_or(form.get("posting_date"))
    j.usage_rights = form.get("usage_rights", "")
    j.exclusivity = form.get("exclusivity", "")
    j.fee = D(form.get("fee"), ZERO)
    j.is_barter = bool(form.get("is_barter"))
    j.barter_value = D(form.get("barter_value"), ZERO)
    j.status = form.get("status") if form.get("status") in JOB_STATUSES else "confirmed"
    if j.id is None:
        j.created_by_id = user.id
        db.add(j)
    db.flush()
    services.audit(db, user, "save_job", "job", j.id)


@router.get("/jobs", response_class=HTMLResponse)
@router.post("/jobs", response_class=HTMLResponse)
@page
def jobs(request, db, user, form):
    lang = user.lang
    if request.method == "POST":
        if not form.get("client_id"):
            raise services.BookError("client_required")
        apply_job(db, user, m.Job(), form)
        return back("/jobs", T("บันทึกแล้ว", "Saved", lang))
    rows = [[link(f"/jobs/{j.id}", j.title), j.client.name, f"{j.posting_date:%d/%m/%Y}" if j.posting_date else "", j.status, baht(j.fee)]
            for j in db.scalars(select(m.Job).order_by(m.Job.id.desc()))]
    blocks = [{"k": "table", "head": [T("งาน", "Job", lang), T("ลูกค้า", "Client", lang), T("วันโพสต์", "Posting", lang),
                                      T("สถานะ", "Status", lang), T("ค่าจ้าง", "Fee", lang)], "rows": rows}]
    if services.can(user, "manage_jobs"):
        blocks.append({"k": "form", "action": "/jobs", "title": T("เพิ่มงาน", "Add job", lang), "fields": job_fields(db, lang),
                       "submit": T("บันทึก", "Save", lang)})
    return render(request, db, user, T("งาน", "Jobs", lang), blocks, "jobs")


@router.get("/jobs/{jid}", response_class=HTMLResponse)
@router.post("/jobs/{jid}", response_class=HTMLResponse)
@page
def job_edit(request, db, user, form, jid: int):
    j = db.get(m.Job, jid) or (_ for _ in ()).throw(NotFound())
    if request.method == "POST":
        apply_job(db, user, j, form)
        return back(f"/jobs/{jid}", T("บันทึกแล้ว", "Saved", user.lang))
    return render(request, db, user, j.title, [{"k": "form", "action": f"/jobs/{jid}", "fields": job_fields(db, user.lang, j),
                                               "submit": T("บันทึก", "Save", user.lang)}], "jobs")


# ---------------------------------------------------------------- documents
@router.get("/documents", response_class=HTMLResponse)
@page
def documents(request, db, user, form):
    lang = user.lang
    typ = request.query_params.get("type", "")
    q = select(m.Document).order_by(m.Document.id.desc()).limit(300)
    if typ in m.DOC_TYPES:
        q = q.where(m.Document.doc_type == typ)
    tabs = [("/documents", T("ทั้งหมด", "All", lang))] + [(f"/documents?type={k}", T(*DOC_LABEL[k], lang)) for k in m.DOC_TYPES]
    rows = [[link(f"/documents/{d.id}", d.number or f"#{d.id}"), T(*DOC_LABEL[d.doc_type], lang), d.client.name,
             f"{d.issue_date:%d/%m/%Y}", pill(doc_state(db, d), lang), baht(d.total)] for d in db.scalars(q)]
    blocks = [{"k": "links", "items": tabs}]
    if services.can(user, "draft_doc"):
        blocks.append({"k": "links", "items": [("/documents/new?type=QT", T("+ ใบเสนอราคา", "+ Quotation", lang)),
                                               ("/documents/new?type=INV", T("+ ใบแจ้งหนี้", "+ Invoice", lang))]})
    blocks.append({"k": "table", "head": [T("เลขที่", "No.", lang), T("ประเภท", "Type", lang), T("ลูกค้า", "Client", lang),
                                          T("วันที่", "Date", lang), T("สถานะ", "Status", lang), T("ยอดรวม", "Total", lang)], "rows": rows})
    return render(request, db, user, T("เอกสาร", "Documents", lang), blocks, "documents")


def parse_lines(form):
    lines = []
    for i in range(1, 6):
        desc = (form.get(f"desc{i}") or "").strip()
        if desc:
            lines.append((desc, D(form.get(f"qty{i}"), Decimal(1)), D(form.get(f"price{i}"), ZERO)))
    if not lines:
        raise services.BookError("no_lines")
    return lines


@router.get("/documents/new", response_class=HTMLResponse)
@router.post("/documents/new", response_class=HTMLResponse)
@page
def document_new(request, db, user, form):
    lang = user.lang
    services.require(user, "draft_doc")
    if request.method == "POST":
        typ = form.get("doc_type") if form.get("doc_type") in (m.QT, m.INV, m.RC) else m.INV
        client = db.get(m.Client, int(form.get("client_id") or 0))
        if client is None:
            raise services.BookError("client_required")
        job = db.get(m.Job, int(form["job_id"])) if form.get("job_id") else None
        d = services.create_document(db, user, typ, client, parse_lines(form), issue_date=date_or(form.get("issue_date")),
                                     due_date=date_or(form.get("due_date")), wht_rate=D(form.get("wht_rate")), job=job,
                                     notes=form.get("notes", ""))
        return back(f"/documents/{d.id}", T("สร้างร่างแล้ว", "Draft created", lang))
    typ = request.query_params.get("type", "INV")
    fields = [{"name": "doc_type", "label": T("ประเภท", "Type", lang), "type": "select", "value": typ,
               "options": [(k, T(*DOC_LABEL[k], lang)) for k in (m.QT, m.INV, m.RC)]},
              {"name": "client_id", "label": T("ลูกค้า", "Client", lang), "type": "select", "options": client_opts(db)},
              {"name": "job_id", "label": T("งาน", "Job", lang), "type": "select",
               "options": [("", "—")] + [(j.id, j.title) for j in db.scalars(select(m.Job).order_by(m.Job.id.desc()).limit(100))]},
              {"name": "issue_date", "label": T("วันที่", "Issue date", lang), "type": "date", "value": dt.date.today()},
              {"name": "due_date", "label": T("ครบกำหนด", "Due date", lang), "type": "date"},
              {"name": "wht_rate", "label": T("หัก ณ ที่จ่าย % (เว้นว่าง=ตามลูกค้า)", "WHT % (blank = client default)", lang), "type": "number"}]
    for i in range(1, 6):
        fields += [{"name": f"desc{i}", "label": T(f"รายการ {i}", f"Line {i}", lang), "cls": "wide"},
                   {"name": f"qty{i}", "label": T("จำนวน", "Qty", lang), "type": "number", "value": 1 if i == 1 else ""},
                   {"name": f"price{i}", "label": T("ราคาต่อหน่วย", "Unit price", lang), "type": "number"}]
    fields.append({"name": "notes", "label": T("หมายเหตุ", "Notes", lang), "type": "textarea"})
    if not db.scalar(select(func.count(m.Client.id))):
        flash(request, "err", T("เพิ่มลูกค้าก่อน", "Add a client first", lang))
    return render(request, db, user, T("เอกสารใหม่", "New document", lang),
                  [{"k": "form", "action": "/documents/new", "fields": fields, "submit": T("บันทึกร่าง", "Save draft", lang)}], "documents")


def get_doc(db, did):
    d = db.get(m.Document, did)
    if d is None:
        raise NotFound()
    return d


@router.get("/documents/{did}", response_class=HTMLResponse)
@page
def document_detail(request, db, user, form, did: int):
    lang = user.lang
    d = get_doc(db, did)
    state = doc_state(db, d)
    info = [(T("ประเภท", "Type", lang), T(*DOC_LABEL[d.doc_type], lang), ""), (T("ลูกค้า", "Client", lang), d.client.name, ""),
            (T("ก่อน VAT", "Subtotal", lang), baht(d.subtotal), ""), (f"VAT {d.vat_rate}%", baht(d.vat_amount), ""),
            (T("ยอดรวม", "Total", lang), baht(d.total), ""), (T(f"หัก ณ ที่จ่าย {d.wht_rate}%", f"WHT {d.wht_rate}%", lang), baht(d.wht_amount), ""),
            (T("ยอดรับสุทธิ", "Net expected", lang), baht(d.net_expected), "inc")]
    if d.doc_type == m.INV and d.status == "issued":
        info.append((T("คงค้าง", "Balance", lang), baht(services.invoice_balance(db, d)), "warn"))
    blocks = [{"k": "html", "html": Markup(f"<p>{pill(state, lang)} {escape(d.reason)}</p>")}, {"k": "kpis", "items": info},
              {"k": "table", "head": [T("รายการ", "Description", lang), T("จำนวน", "Qty", lang), T("ราคา", "Price", lang), T("รวม", "Amount", lang)],
               "rows": [[ln.description, f"{ln.quantity:g}", baht(ln.unit_price), baht(ln.amount)] for ln in d.lines]}]
    acts = [(f"/d/{web_links.pdf_token(d.id)}", T("ดู / ดาวน์โหลด PDF", "View / download PDF", lang))]
    if d.doc_type == m.INV and d.status != "void":
        acts.append((f"/documents/{d.id}/schedule", T("มัดจำ / งวดชำระ", "Deposit / instalments", lang)))
    blocks.append({"k": "links", "items": acts})
    btns = []
    if d.status == "draft" and services.can(user, "confirm_doc"):
        btns.append(postbtn(f"/documents/{d.id}/confirm", T("ยืนยันและออกเลขที่", "Confirm & issue", lang)))
    if d.status == "draft" and services.can(user, "draft_doc"):
        btns.append(postbtn(f"/documents/{d.id}/delete", T("ลบร่าง", "Delete draft", lang)))
    if d.doc_type == m.QT and d.status == "issued" and services.can(user, "draft_doc"):
        btns.append(postbtn(f"/documents/{d.id}/convert", T("แปลงเป็นใบแจ้งหนี้", "Convert to invoice", lang)))
    if btns:
        blocks.append({"k": "html", "html": Markup('<div class="actions">' + "".join(btns) + "</div>")})
    if d.doc_type == m.INV and d.status == "issued" and services.can(user, "record_payment") and state != "paid":
        blocks.append({"k": "form", "action": f"/documents/{d.id}/pay", "title": T("บันทึกรับเงิน", "Record payment", lang), "fields": [
            {"name": "cash", "label": T("เงินที่ได้รับจริง", "Cash received", lang), "type": "number", "value": services.invoice_balance(db, d)},
            {"name": "date", "label": T("วันที่รับ", "Date received", lang), "type": "date", "value": dt.date.today()},
            {"name": "wht_rate", "label": T("หัก ณ ที่จ่าย % (ไม่บังคับ)", "WHT % (optional)", lang), "type": "number"},
            {"name": "bank_fee", "label": T("ค่าธรรมเนียมธนาคาร", "Bank fee", lang), "type": "number"},
            {"name": "slip", "label": T("สลิป", "Slip", lang), "type": "file"}], "submit": T("บันทึก", "Save", lang)})
    if d.doc_type == m.RC and d.status == "issued" and services.can(user, "draft_doc"):
        fields = [{"name": "doc_type", "label": T("ประเภท", "Type", lang), "type": "select",
                   "options": [(m.CN, T(*DOC_LABEL[m.CN], lang)), (m.DN, T(*DOC_LABEL[m.DN], lang))]},
                  {"name": "reason", "label": T("เหตุผล (จำเป็น)", "Reason (required)", lang)},
                  {"name": "desc1", "label": T("รายการ", "Description", lang)},
                  {"name": "qty1", "label": T("จำนวน", "Qty", lang), "type": "number", "value": 1},
                  {"name": "price1", "label": T("มูลค่า (ก่อน VAT)", "Amount (before VAT)", lang), "type": "number"}]
        blocks.append({"k": "form", "action": f"/documents/{d.id}/note", "title": T("ใบลดหนี้ / ใบเพิ่มหนี้", "Credit / debit note", lang),
                       "fields": fields, "submit": T("สร้างร่าง", "Create draft", lang)})
    if d.status == "issued" and services.can(user, "void_doc"):
        blocks.append({"k": "form", "action": f"/documents/{d.id}/void", "title": T("ยกเลิกเอกสาร", "Void document", lang),
                       "fields": [{"name": "reason", "label": T("เหตุผล", "Reason", lang)}], "submit": T("ยกเลิก", "Void", lang)})
    pays = db.scalars(select(m.Payment).where((m.Payment.invoice_id == d.id) | (m.Payment.receipt_id == d.id))).all()
    if pays:
        blocks += [{"k": "h", "text": T("ประวัติการรับเงิน", "Payments", lang)},
                   {"k": "table", "head": [T("วันที่", "Date", lang), T("รับจริง", "Received", lang), "WHT", T("ใบเสร็จ", "Receipt", lang), T("สลิป", "Slip", lang)],
                    "rows": [[f"{p.received_date:%d/%m/%Y}", baht(p.amount_received), baht(p.wht_amount),
                              link(f"/documents/{p.receipt_id}", p.receipt.number or T("ร่าง", "Draft", lang)) if p.receipt else "",
                              link(f"/files/{p.slip_path}", "📎") if p.slip_path else ""] for p in pays]}]
    return render(request, db, user, f"{T(*DOC_LABEL[d.doc_type], lang)} {d.number or T('(ร่าง)', '(draft)', lang)}", blocks, "documents")


@router.post("/documents/{did}/confirm")
@page
def doc_confirm(request, db, user, form, did: int):
    d = services.confirm_document(db, user, get_doc(db, did))
    return back(f"/documents/{did}", T("ออกเอกสารแล้ว", "Issued", user.lang) + f" {d.number}")


@router.post("/documents/{did}/delete")
@page
def doc_delete(request, db, user, form, did: int):
    services.delete_draft(db, user, get_doc(db, did))
    return back("/documents", T("ลบแล้ว", "Deleted", user.lang))


@router.post("/documents/{did}/void")
@page
def doc_void(request, db, user, form, did: int):
    services.void_document(db, user, get_doc(db, did), form.get("reason", ""))
    return back(f"/documents/{did}", T("ยกเลิกแล้ว", "Voided", user.lang))


@router.post("/documents/{did}/convert")
@page
def doc_convert(request, db, user, form, did: int):
    inv = services.convert_quote(db, user, get_doc(db, did))
    return back(f"/documents/{inv.id}", T("สร้างใบแจ้งหนี้ร่างแล้ว", "Draft invoice created", user.lang))


@router.post("/documents/{did}/pay")
@page
def doc_pay(request, db, user, form, did: int):
    p = services.record_payment(db, user, get_doc(db, did), D(form.get("cash"), ZERO), received_date=date_or(form.get("date")),
                                wht_rate=D(form.get("wht_rate")), slip_path=save_upload(form.get("slip"), "slips"),
                                bank_fee=D(form.get("bank_fee"), ZERO))
    return back(f"/documents/{did}", T("บันทึกรับเงินแล้ว", "Payment recorded", user.lang) + f" {baht(p.amount_received)}")


@router.post("/documents/{did}/note")
@page
def doc_note(request, db, user, form, did: int):
    rc = get_doc(db, did)
    if not (form.get("reason") or "").strip():
        raise services.BookError("reason_required")
    typ = m.DN if form.get("doc_type") == m.DN else m.CN
    d = services.create_document(db, user, typ, rc.client, parse_lines(form), ref=rc, reason=form.get("reason"), wht_rate=rc.wht_rate)
    return back(f"/documents/{d.id}", T("สร้างร่างแล้ว", "Draft created", user.lang))


# ---------------------------------------------------------------- income
@router.get("/income", response_class=HTMLResponse)
@router.post("/income", response_class=HTMLResponse)
@page
def income(request, db, user, form):
    lang = user.lang
    if request.method == "POST":
        services.add_other_income(db, user, date_or(form.get("date"), dt.date.today()), form.get("source", "").strip() or "-",
                                  D(form.get("amount"), ZERO), description=form.get("description", ""),
                                  currency=(form.get("currency") or "THB").upper()[:3], original_amount=D(form.get("original_amount")),
                                  wht_amount=D(form.get("wht_amount"), ZERO), fx_rate=D(form.get("fx_rate")),
                                  fx_source=form.get("fx_source", ""), vat_treatment=form.get("vat_treatment", "out"))
        return back("/income", T("บันทึกแล้ว", "Saved", lang))
    pays = db.scalars(select(m.Payment).order_by(m.Payment.received_date.desc()).limit(200)).all()
    others = db.scalars(select(m.OtherIncome).order_by(m.OtherIncome.income_date.desc()).limit(200)).all()
    blocks = [{"k": "h", "text": T("เงินรับจากลูกค้า", "Payments received", lang)},
              {"k": "table", "head": [T("วันที่", "Date", lang), T("ลูกค้า", "Client", lang), T("ใบแจ้งหนี้", "Invoice", lang),
                                      T("รับจริง", "Received", lang), "WHT"],
               "rows": [[f"{p.received_date:%d/%m/%Y}", p.client.name, link(f"/documents/{p.invoice_id}", p.invoice.number or "") if p.invoice else "",
                         baht(p.amount_received), baht(p.wht_amount)] for p in pays]},
              {"k": "h", "text": T("รายได้อื่น", "Other income", lang)},
              {"k": "table", "head": [T("วันที่", "Date", lang), T("แหล่งที่มา", "Source", lang), T("สกุลเงิน", "Currency", lang),
                                      T("จำนวน (บาท)", "Amount (THB)", lang), "VAT"],
               "rows": [[f"{o.income_date:%d/%m/%Y}", o.source, f"{o.currency} {o.original_amount or ''}", baht(o.amount), o.vat_treatment] for o in others]}]
    if services.can(user, "record_payment"):
        blocks.append({"k": "form", "action": "/income", "title": T("เพิ่มรายได้อื่น", "Add other income", lang), "fields": [
            {"name": "date", "label": T("วันที่", "Date", lang), "type": "date", "value": dt.date.today()},
            {"name": "source", "label": T("แหล่งที่มา", "Source", lang)},
            {"name": "description", "label": T("รายละเอียด", "Description", lang)},
            {"name": "amount", "label": T("จำนวน (บาท)", "Amount (THB)", lang), "type": "number"},
            {"name": "currency", "label": T("สกุลเงิน", "Currency", lang), "value": "THB"},
            {"name": "original_amount", "label": T("จำนวนเงินต้นฉบับ", "Original amount", lang), "type": "number"},
            {"name": "fx_rate", "label": T("อัตราแลกเปลี่ยน", "FX rate", lang), "type": "number"},
            {"name": "fx_source", "label": T("ที่มาอัตรา (เช่น ธปท.)", "FX source (e.g. BOT rate)", lang)},
            {"name": "wht_amount", "label": T("ภาษีหัก ณ ที่จ่าย", "WHT withheld", lang), "type": "number"},
            {"name": "vat_treatment", "label": "VAT", "type": "select", "options": [("7", "7%"), ("0", "0%"), ("out", T("นอกขอบเขต", "Out of scope", lang))]}],
            "submit": T("บันทึก", "Save", lang)})
    return render(request, db, user, T("รายรับ", "Income", lang), blocks, "income")


# ---------------------------------------------------------------- expenses
CATS = ["production", "talent", "equipment", "software", "ads", "travel", "meals", "office", "rent", "utilities",
        "professional_fees", "bank_fees", "other"]


def expense_fields(lang, pre=None):
    pre = pre or {}
    g = pre.get
    return [
        {"name": "date", "label": T("วันที่", "Date", lang), "type": "date", "value": g("date") or dt.date.today()},
        {"name": "vendor", "label": T("ผู้ขาย", "Vendor", lang), "value": g("vendor", "")},
        {"name": "vendor_tax_id", "label": T("เลขผู้เสียภาษีผู้ขาย", "Vendor tax ID", lang), "value": g("tax_id", "")},
        {"name": "vendor_branch", "label": T("สาขา", "Branch", lang)},
        {"name": "tax_invoice_no", "label": T("เลขที่ใบกำกับภาษี", "Tax invoice no.", lang), "value": g("tax_invoice_no", "")},
        {"name": "category", "label": T("หมวด", "Category", lang), "type": "select", "options": [(c, c) for c in CATS]},
        {"name": "description", "label": T("รายละเอียด", "Description", lang), "value": g("description", "")},
        {"name": "total", "label": T("ยอดรวม", "Total", lang), "type": "number", "value": g("amount", "")},
        {"name": "vat_included", "label": T("รวม VAT แล้ว", "VAT included", lang), "type": "checkbox"},
        {"name": "vat_amount", "label": T("หรือระบุ VAT", "or VAT amount", lang), "type": "number", "value": g("vat_amount", "")},
        {"name": "wht_rate", "label": T("หัก ณ ที่จ่าย %", "WHT %", lang), "type": "number"},
        {"name": "payee_type", "label": T("ผู้รับเงิน", "Payee type", lang), "type": "select",
         "options": [("company", T("นิติบุคคล (ภ.ง.ด.53)", "Company (PND53)", lang)), ("individual", T("บุคคล (ภ.ง.ด.3)", "Individual (PND3)", lang))]},
        {"name": "payee_address", "label": T("ที่อยู่ผู้รับเงิน", "Payee address", lang)},
        {"name": "income_type", "label": T("ประเภทเงินได้", "Income type", lang), "type": "select",
         "options": [("40(2)", "40(2)"), ("40(8)", "40(8)"), ("3 tredecim", "3 tredecim")]},
        {"name": "paid_date", "label": T("วันที่จ่าย", "Paid date", lang), "type": "date"},
        {"name": "is_foreign_service", "label": T("บริการต่างประเทศ (ภ.พ.36)", "Foreign service (PP36)", lang), "type": "checkbox"},
        {"name": "receipt", "label": T("ใบเสร็จ", "Receipt", lang), "type": "file", "accept": "image/*,application/pdf"},
        {"name": "inbox_id", "label": "Inbox #", "value": g("inbox_id", ""), "type": "hidden"},
    ]


def read_inbox_item(db, item) -> dict:
    """Pull details out of an inbox photo/PDF once, and keep the result on the item."""
    info = receipt_reader.load(item.extracted)
    if not info:
        own = services.get_company(db).tax_id or ""
        info = receipt_reader.read_file(settings.files_dir / item.path, own)
        item.extracted = receipt_reader.to_json(info)
        if info.get("kind") in ("slip", "tawi50"):
            item.kind = info["kind"]
    return info


def scan_summary(info: dict, lang: str) -> str:
    if not info or not info.get("found"):
        return ""
    bits = [escape(info.get("vendor") or "")]
    if info.get("amount"):
        bits.append(baht(D(info["amount"])))
    if info.get("vat_amount"):
        bits.append("VAT " + baht(D(info["vat_amount"])))
    if info.get("date"):
        bits.append(escape(info["date"]))
    return f'<p class="scan">✨ {" · ".join(b for b in bits if b)}</p>'


SCAN_NOTE = {
    "claude": ("จินนี่อ่านใบเสร็จนี้ให้แล้ว ตรวจตัวเลขก่อนบันทึก", "Jinny read this receipt for you. Check the numbers, then save."),
    "pdf_text": ("อ่านข้อมูลจาก PDF แล้ว ตรวจตัวเลขก่อนบันทึก", "Read from the PDF. Check the numbers, then save."),
    "ocr": ("อ่านจากรูปด้วย OCR แล้ว ตรวจตัวเลขก่อนบันทึก", "Read from the photo with OCR. Check the numbers, then save."),
    "none": ("อ่านรายละเอียดจากไฟล์นี้ไม่ได้ กรอกเองได้เลย (เปิดโหมดจินนี่อัจฉริยะเพื่ออ่านรูปถ่ายอัตโนมัติ)",
             "Couldn't read details from this file, please fill them in. (Smart mode reads photos automatically.)"),
}


@router.get("/expenses", response_class=HTMLResponse)
@router.post("/expenses", response_class=HTMLResponse)
@page
def expenses(request, db, user, form):
    lang = user.lang
    if request.method == "POST":
        path = save_upload(form.get("receipt"), "receipts")
        inbox = db.get(m.ReceiptInbox, int(form["inbox_id"])) if form.get("inbox_id") else None
        if inbox and not path:
            path = inbox.path
        e = services.add_expense(db, user, date_or(form.get("date"), dt.date.today()), form.get("vendor", "").strip() or "-",
                                 D(form.get("total"), ZERO), vat_included=bool(form.get("vat_included")), vat_amount=D(form.get("vat_amount")),
                                 category=form.get("category", "other"), description=form.get("description", ""),
                                 vendor_tax_id=form.get("vendor_tax_id", ""), tax_invoice_no=form.get("tax_invoice_no", ""),
                                 wht_rate=D(form.get("wht_rate"), ZERO), payee_type=form.get("payee_type", "company"), receipt_path=path,
                                 paid_date=date_or(form.get("paid_date")), payee_address=form.get("payee_address", ""),
                                 income_type=form.get("income_type", "40(2)"), is_foreign_service=bool(form.get("is_foreign_service")),
                                 vendor_branch=form.get("vendor_branch", ""))
        if inbox:
            e.receipt_inbox_id = inbox.id
            inbox.expense_id, inbox.status = e.id, "reviewed"
        return back("/expenses", T("บันทึกแล้ว", "Saved", lang))
    rows = []
    for e in db.scalars(select(m.Expense).order_by(m.Expense.expense_date.desc()).limit(300)):
        rev = (T("ตรวจแล้ว", "Reviewed", lang) if e.reviewed else
               (link(f"/expenses/{e.id}", T("ตรวจ", "Review", lang)) if services.can(user, "review_expense") else T("รอตรวจ", "Pending", lang)))
        rows.append([f"{e.expense_date:%d/%m/%Y}", e.vendor, e.category, baht(e.total), baht(e.vat_amount), baht(e.wht_amount),
                     link(f"/files/{e.receipt_path}", "📎") if e.receipt_path else Markup('<span class="warn">—</span>'), rev])
    pre = {}
    note = None
    ib = request.query_params.get("from_inbox")
    item = db.get(m.ReceiptInbox, int(ib)) if ib and ib.isdigit() else None
    if item and item.personal and user.role != m.OWNER:
        item = None
    if item:
        info = read_inbox_item(db, item)
        pre.update({k: v for k, v in info.items() if v})
        pre["inbox_id"] = str(item.id)
        n_th, n_en = SCAN_NOTE["none" if not info.get("found") else info.get("method", "none")]
        note = T(n_th, n_en, lang)
    blocks = [{"k": "form", "id": "scan", "action": "/expenses/scan", "title": T("📷 ถ่ายรูปใบเสร็จ", "📷 Snap a receipt", lang),
               "fields": [{"name": "files", "label": T("รูปหรือ PDF (เลือกได้หลายไฟล์)", "Photo or PDF (several at once is fine)", lang),
                           "type": "file", "multiple": True, "accept": "image/*,application/pdf"}],
               "submit": T("อ่านใบเสร็จ", "Read receipt", lang)},
              {"k": "form", "id": "new", "action": "/expenses", "title": T("เพิ่มค่าใช้จ่าย", "Add expense", lang), "fields": expense_fields(lang, pre),
               "submit": T("บันทึก", "Save", lang)},
              {"k": "table", "head": [T("วันที่", "Date", lang), T("ผู้ขาย", "Vendor", lang), T("หมวด", "Category", lang), T("ยอดรวม", "Total", lang),
                                      "VAT", "WHT", T("ใบเสร็จ", "Receipt", lang), T("ตรวจ", "Review", lang)], "rows": rows}]
    if item:
        blocks = blocks[1:]
        blocks.insert(0, {"k": "html", "html": Markup(
            f'<div class="card form scanbox">{thumb(item)}<p>{escape(note or "")}</p>'
            f'<p class="muted">{link("/files/" + item.path, item.original_name or item.path)}</p></div>')})
    return render(request, db, user, T("ค่าใช้จ่าย", "Expenses", lang), blocks, "expenses")


@router.post("/expenses/scan")
@page
def expenses_scan(request, db, user, form):
    """Snap one or more receipts: store each in the inbox, read it, then open the pre-filled expense form."""
    services.require(user, "add_expense")
    lang = user.lang
    items = []
    for up in form.getlist("files"):
        rel = save_upload(up, "inbox")
        if rel:
            it = services.add_to_inbox(db, user, rel, original_name=up.filename)
            read_inbox_item(db, it)
            items.append(it)
    if not items:
        return back("/expenses", T("ยังไม่ได้เลือกไฟล์", "No file chosen", lang))
    if len(items) == 1:
        return RedirectResponse(f"/expenses?from_inbox={items[0].id}#new", status_code=303)
    return back("/inbox", T(f"อ่านใบเสร็จ {len(items)} ใบแล้ว กด สร้างค่าใช้จ่าย ทีละใบ",
                            f"Read {len(items)} receipts. Press Create expense on each one.", lang))


@router.get("/expenses/{eid}", response_class=HTMLResponse)
@router.post("/expenses/{eid}", response_class=HTMLResponse)
@page
def expense_review(request, db, user, form, eid: int):
    e = db.get(m.Expense, eid) or (_ for _ in ()).throw(NotFound())
    lang = user.lang
    if request.method == "POST":
        services.review_expense(db, user, e, claimable=bool(form.get("claimable")), note=form.get("note", ""),
                                category=form.get("category") or None)
        return back("/expenses", T("ตรวจแล้ว", "Reviewed", lang))
    return render(request, db, user, f"{e.vendor} · {baht(e.total)}", [
        {"k": "kpis", "items": [("VAT", baht(e.vat_amount), ""), ("WHT", baht(e.wht_amount), ""), (T("ก่อน VAT", "Before VAT", lang), baht(e.amount_before_vat), "")]},
        {"k": "form", "action": f"/expenses/{eid}", "fields": [
            {"name": "claimable", "label": T("ขอคืนภาษีซื้อได้", "Input VAT claimable", lang), "type": "checkbox", "value": e.input_vat_claimable},
            {"name": "category", "label": T("หมวด", "Category", lang), "type": "select", "value": e.category, "options": [(c, c) for c in CATS]},
            {"name": "note", "label": T("หมายเหตุผู้ทำบัญชี", "Accountant note", lang), "type": "textarea", "value": e.accountant_note}],
         "submit": T("ตรวจแล้ว", "Mark reviewed", lang)}], "expenses")


# ---------------------------------------------------------------- receipt inbox
def thumb(item):
    href = f"/files/{item.path}"
    is_img = item.path.lower().rsplit(".", 1)[-1] in ("jpg", "jpeg", "png", "gif", "webp")
    pic = f'<img src="{escape(href)}" alt="">' if is_img else '<div style="font-size:48px;text-align:center">📄</div>'
    return pic


@router.get("/inbox", response_class=HTMLResponse)
@router.post("/inbox", response_class=HTMLResponse)
@page
def inbox(request, db, user, form):
    lang = user.lang
    if request.method == "POST":
        n = 0
        personal = bool(form.get("personal")) and user.role == m.OWNER
        for up in form.getlist("files"):
            rel = save_upload(up, "personal" if personal else "inbox")
            if rel:
                it = services.add_to_inbox(db, user, rel, original_name=up.filename, personal=personal)
                if not personal:
                    read_inbox_item(db, it)
                n += 1
        return back("/personal" if personal else "/inbox", T(f"อัปโหลด {n} ไฟล์", f"Uploaded {n} file(s)", lang))
    status = request.query_params.get("status", "new")
    items = db.scalars(select(m.ReceiptInbox).where(m.ReceiptInbox.personal.is_(False), m.ReceiptInbox.status == status)
                       .order_by(m.ReceiptInbox.id.desc()).limit(200)).all()
    cards = []
    for it in items:
        acts = ""
        if it.status == "new":
            acts = (f'<a class="btn" href="/expenses?from_inbox={it.id}">{T("สร้างค่าใช้จ่าย", "Create expense", lang)}</a> '
                    + postbtn(f"/inbox/{it.id}/ignore", T("ข้าม", "Ignore", lang)))
        info = receipt_reader.load(it.extracted)
        cards.append(f'<div class="card form">{thumb(it)}{scan_summary(info, lang)}'
                     f'<p class="muted">{escape(it.original_name)} · {it.created_at:%d/%m}</p>{acts}</div>')
    return render(request, db, user, T("กล่องใบเสร็จ", "Receipt inbox", lang), [
        {"k": "links", "items": [("/inbox?status=new", T("ใหม่", "New", lang)), ("/inbox?status=reviewed", T("ตรวจแล้ว", "Reviewed", lang)),
                                 ("/inbox?status=ignored", T("ข้ามแล้ว", "Ignored", lang))]},
        {"k": "form", "action": "/inbox", "title": T("อัปโหลดใบเสร็จ", "Upload receipts", lang),
         "fields": [{"name": "files", "label": T("ไฟล์ (เลือกได้หลายไฟล์)", "Files (multiple)", lang), "type": "file", "multiple": True}],
         "submit": T("อัปโหลด", "Upload", lang)},
        {"k": "html", "html": Markup('<div class="thumbs">' + "".join(cards) + "</div>")}], "inbox")


@router.post("/inbox/{iid}/ignore")
@page
def inbox_ignore(request, db, user, form, iid: int):
    it = db.get(m.ReceiptInbox, iid) or (_ for _ in ()).throw(NotFound())
    if it.personal and user.role != m.OWNER:
        raise NotFound()
    services.require(user, "add_expense")
    it.status = "ignored"
    services.audit(db, user, "ignore_inbox", "inbox", it.id)
    return back("/personal" if it.personal else "/inbox")


# ---------------------------------------------------------------- profit
def ym(request, today=None):
    today = today or dt.date.today()
    try:
        y, mo = (int(x) for x in request.query_params.get("month", f"{today:%Y-%m}").split("-"))
        return y, mo
    except ValueError:
        return today.year, today.month


def month_picker(path, y, mo, lang, extra=""):
    return {"k": "html", "html": Markup(f'<form class="actions" method="get" action="{path}"><input type="month" name="month" value="{y}-{mo:02d}" style="max-width:200px">'
                                        f'{extra}<button class="btn" style="margin:0">{T("แสดง", "Show", lang)}</button></form>')}


@router.get("/profit", response_class=HTMLResponse)
@page
def profit(request, db, user, form):
    need(user, "view_finance")
    lang = user.lang
    y, mo = ym(request)
    basis = request.query_params.get("basis", "accrual")
    sel = (f'<select name="basis" style="max-width:200px"><option value="accrual">{T("ตามใบแจ้งหนี้", "Accrual (billed)", lang)}</option>'
           f'<option value="cash" {"selected" if basis == "cash" else ""}>{T("ตามเงินสดรับ", "Cash (received)", lang)}</option></select>')
    rows = []
    tot = [ZERO, ZERO]
    for i, s in reports.monthly_series(db, y):
        rev = (s.cash_in + s.other_income) if basis == "cash" else s.revenue
        rows.append([calendar.month_abbr[i], baht(rev), baht(s.expenses), baht(rev - s.expenses)])
        tot[0] += rev
        tot[1] += s.expenses
    rows.append([T("รวม", "Total", lang), baht(tot[0]), baht(tot[1]), baht(tot[0] - tot[1])])
    s0, e0 = month_start(dt.date(y, mo, 1))
    s = reports.summarize(db, s0, e0)
    return render(request, db, user, T("กำไรขาดทุน", "Profit & loss", lang) + f" {y}", [
        month_picker("/profit", y, mo, lang, sel),
        {"k": "table", "head": [T("เดือน", "Month", lang), T("รายได้", "Revenue", lang), T("ค่าใช้จ่าย", "Expenses", lang), T("กำไร", "Profit", lang)], "rows": rows},
        {"k": "h", "text": T(f"ค่าใช้จ่ายตามหมวด {mo}/{y}", f"Expenses by category {mo}/{y}", lang)},
        {"k": "table", "head": [T("หมวด", "Category", lang), T("ยอด", "Amount", lang)], "rows": [[k, baht(v)] for k, v in sorted(s.by_category.items())]},
        {"k": "h", "text": T(f"รายได้ตามลูกค้า {mo}/{y}", f"Revenue by client {mo}/{y}", lang)},
        {"k": "table", "head": [T("ลูกค้า", "Client", lang), T("ยอด", "Amount", lang)], "rows": [[k, baht(v)] for k, v in sorted(s.by_client.items())]}],
        "profit")


# ---------------------------------------------------------------- tax
@router.get("/tax", response_class=HTMLResponse)
@page
def tax_page(request, db, user, form):
    need(user, "view_finance")
    lang = user.lang
    y, mo = ym(request)
    s0, e0 = month_start(dt.date(y, mo, 1))
    s = reports.summarize(db, s0, e0)
    est = reports.tax_estimate(db, y)
    company = services.get_company(db)
    wht = reports.wht_payable_rows(db, y, mo)
    vh = [T("วันที่", "Date", lang), T("เลขที่", "No.", lang), T("ชื่อ", "Name", lang), T("เลขผู้เสียภาษี", "Tax ID", lang),
          T("มูลค่า", "Base", lang), "VAT", T("รวม", "Total", lang)]
    sales = [[f"{r['date']:%d/%m/%Y}", r["number"], r["client"], r["tax_id"], baht(r["base"]), baht(r["vat"]), baht(r["total"])]
             for r in reports.sales_tax_rows(db, y, mo)]
    purch = [[f"{r['date']:%d/%m/%Y}", r["number"], r["vendor"], r["tax_id"], baht(r["base"]), baht(r["vat"]), baht(r["total"])]
             for r in reports.purchase_tax_rows(db, y, mo)]
    has_wht = bool(wht)
    dls = [[d.form, T(d.label_th, d.label_en, lang), d.period, f"{d.paper_due:%d/%m/%Y}", f"{d.efile_due:%d/%m/%Y}"]
           for d in tax.upcoming_deadlines(dt.date.today(), company, has_wht, days=120)]
    return render(request, db, user, T("ภาษี", "Tax", lang), [
        {"k": "html", "html": Markup(f'<div class="flash">{T("ตัวเลขเป็นการประมาณ ผู้ทำบัญชีจะเป็นผู้ยืนยันก่อนยื่น", "Estimates only — your accountant confirms before filing.", lang)}</div>')},
        month_picker("/tax", y, mo, lang),
        {"k": "kpis", "items": [(T("ภาษีขาย", "Output VAT", lang), baht(s.output_vat), ""), (T("ภาษีซื้อ", "Input VAT", lang), baht(s.input_vat), ""),
                                (T("VAT ต้องชำระ (ภ.พ.30)", "VAT payable (PP30)", lang), baht(s.vat_payable), "warn" if s.vat_payable > 0 else "inc"),
                                (T("หัก ณ ที่จ่าย ภ.ง.ด.3", "WHT to remit PND3", lang), baht(s.wht_to_remit_pnd3), ""),
                                (T("หัก ณ ที่จ่าย ภ.ง.ด.53", "WHT to remit PND53", lang), baht(s.wht_to_remit_pnd53), ""),
                                (T("ภาษีถูกหักไว้ (เครดิต)", "WHT withheld by clients", lang), baht(s.wht_credit, ), "")]},
        {"k": "h", "text": T("ประมาณการภาษีเงินได้", "Income tax estimate", lang) + f" {y}"},
        {"k": "kpis", "items": [(T("กำไรสะสม", "Profit YTD", lang), baht(est.profit_ytd), ""),
                                (T("กำไรคาดการณ์ทั้งปี", "Projected profit", lang), baht(est.projected_profit), ""),
                                (T("ภาษีคาดการณ์", "Projected tax", lang), baht(est.income_tax_projected), "warn"),
                                (T("ภาษีถูกหักสะสม", "WHT credits YTD", lang), baht(est.wht_credit_ytd), ""),
                                (T("คงเหลือหลังหักเครดิต", "Balance after credits", lang), baht(est.balance_after_credits), ""),
                                (T("ภ.ง.ด.51 ครึ่งปี", "Half-year PND51", lang), baht(est.half_year_estimate), "")]},
        {"k": "h", "text": T("รายงานภาษีขาย", "Sales tax report", lang)}, {"k": "table", "head": vh, "rows": sales},
        {"k": "h", "text": T("รายงานภาษีซื้อ", "Purchase tax report", lang)}, {"k": "table", "head": vh, "rows": purch},
        {"k": "h", "text": T("หัก ณ ที่จ่ายที่ต้องนำส่ง", "WHT to remit", lang)},
        {"k": "table", "head": [T("วันที่", "Date", lang), T("ผู้รับ", "Payee", lang), T("แบบ", "Form", lang), T("ยอดจ่าย", "Paid", lang), "WHT"],
         "rows": [[f"{e.expense_date:%d/%m/%Y}", e.vendor, "PND3" if e.payee_type == "individual" else "PND53", baht(e.amount_before_vat), baht(e.wht_amount)] for e in wht]},
        {"k": "h", "text": T("ปฏิทินยื่นภาษี", "Filing calendar", lang)},
        {"k": "table", "head": [T("แบบ", "Form", lang), T("รายการ", "Item", lang), T("งวด", "Period", lang), T("กระดาษ", "Paper due", lang), T("ออนไลน์", "e-Filing due", lang)], "rows": dls}],
        "tax")


# ---------------------------------------------------------------- 50 tawi
@router.get("/tawi50", response_class=HTMLResponse)
@page
def tawi50(request, db, user, form):
    lang = user.lang
    company = services.get_company(db)
    pend = db.scalars(select(m.Payment).where(m.Payment.tawi50_status.in_(["pending", "e_wht_verify"])).order_by(m.Payment.received_date)).all()
    blocks = [{"k": "h", "text": T("รอรับ 50 ทวิ", "Waiting for 50 Tawi", lang)}]
    rows = []
    for p in pend:
        tid = f"req{p.id}"
        txt = reports.tawi50_request_text(p, company)
        mark = Markup(f'<form class="inline" method="post" action="/tawi50/{p.id}" enctype="multipart/form-data">'
                      f'<input type="file" name="file" style="max-width:180px"><button class="btn">{T("ได้รับแล้ว", "Mark received", lang)}</button></form>')
        copy = Markup(f'<pre id="{tid}" style="display:none">{escape(txt)}</pre><button class="btn" data-copy="{tid}">{T("คัดลอกข้อความทวง", "Copy reminder", lang)}</button>')
        status = T("ตรวจ e-WHT", "Check e-WHT", lang) if p.tawi50_status == "e_wht_verify" else T("รอเอกสาร", "Pending", lang)
        rows.append([f"{p.received_date:%d/%m/%Y}", p.client.name, baht(p.wht_amount), status, copy, mark])
    blocks.append({"k": "table", "head": [T("วันที่รับเงิน", "Paid", lang), T("ลูกค้า", "Client", lang), "WHT", T("สถานะ", "Status", lang), "", ""], "rows": rows})
    got = db.scalars(select(m.Payment).where(m.Payment.tawi50_status == "received").order_by(m.Payment.tawi50_received_date.desc()).limit(200)).all()
    blocks += [{"k": "h", "text": T("ได้รับแล้ว", "Received", lang)},
               {"k": "table", "head": [T("วันที่ได้รับ", "Received", lang), T("ลูกค้า", "Client", lang), "WHT", T("ไฟล์", "File", lang)],
                "rows": [[f"{p.tawi50_received_date:%d/%m/%Y}" if p.tawi50_received_date else "", p.client.name, baht(p.wht_amount),
                          link(f"/files/{p.tawi50_path}", "📎") if p.tawi50_path else ""] for p in got]}]
    return render(request, db, user, "50 ทวิ", blocks, "tawi50")


@router.post("/tawi50/{pid}")
@page
def tawi50_mark(request, db, user, form, pid: int):
    p = db.get(m.Payment, pid) or (_ for _ in ()).throw(NotFound())
    services.mark_tawi50(db, user, p, path=save_upload(form.get("file"), "tawi50"))
    return back("/tawi50", T("บันทึกแล้ว", "Saved", user.lang))


# ---------------------------------------------------------------- reports
@router.get("/reports", response_class=HTMLResponse)
@page
def reports_page(request, db, user, form):
    need(user, "export")
    lang = user.lang
    y, mo = ym(request)
    probs = services.month_close_problems(db, y, mo)
    locked = services.is_month_locked(db, dt.date(y, mo, 1))
    labels = {"draft_receipts": T("ใบเสร็จร่างที่ยังไม่ออก", "Draft receipts not issued", lang),
              "unreviewed_expenses": T("ค่าใช้จ่ายยังไม่ตรวจ", "Expenses not reviewed", lang),
              "expenses_without_receipt": T("ค่าใช้จ่ายไม่มีใบเสร็จ", "Expenses without receipt", lang),
              "inbox_new": T("ใบเสร็จใหม่ในกล่อง", "New receipts in inbox", lang)}
    rows = [[labels.get(k, k), Markup(f'<span class="{"warn" if v else "inc"}">{len(v) if v else "✓"}</span>')] for k, v in probs.items()]
    hidden = f'<input type="hidden" name="month" value="{y}-{mo:02d}">'
    lockbtn = (postbtn("/reports/unlock", T("ปลดล็อกเดือน", "Unlock month", lang), hidden) if locked and user.role == m.OWNER else
               "" if locked else postbtn("/reports/lock", T("ปิดงวด / ล็อกเดือน", "Close & lock month", lang), hidden))
    q = f"?month={y}-{mo:02d}"
    return render(request, db, user, T("รายงาน", "Reports", lang), [
        month_picker("/reports", y, mo, lang),
        {"k": "links", "items": [(f"/reports/xlsx{q}", T("ดาวน์โหลด Excel ประจำเดือน", "Download month XLSX", lang)),
                                 (f"/reports/pnd/individual{q}", T("ใบแนบ ภ.ง.ด.3 (CSV)", "PND3 attachment (CSV)", lang)),
                                 (f"/reports/pnd/company{q}", T("ใบแนบ ภ.ง.ด.53 (CSV)", "PND53 attachment (CSV)", lang))]},
        {"k": "h", "text": T("ตรวจก่อนปิดงวด", "Month-close checklist", lang) + (T(" (ล็อกแล้ว)", " (locked)", lang) if locked else "")},
        {"k": "table", "head": [T("รายการ", "Check", lang), T("จำนวน", "Count", lang)], "rows": rows},
        {"k": "html", "html": Markup(lockbtn)}], "reports")


@router.get("/reports/xlsx")
@page
def reports_xlsx(request, db, user, form):
    need(user, "export")
    y, mo = ym(request)
    return Response(reports.export_month_xlsx(db, y, mo), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="books-{y}-{mo:02d}.xlsx"'})


@router.get("/reports/pnd/{payee}")
@page
def reports_pnd(request, db, user, form, payee: str):
    need(user, "export")
    y, mo = ym(request)
    if payee not in ("individual", "company"):
        raise NotFound()
    name = "pnd3" if payee == "individual" else "pnd53"
    return Response(reports.pnd_attachment_csv(db, y, mo, payee).encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}-{y}-{mo:02d}.csv"'})


@router.post("/reports/lock")
@page
def reports_lock(request, db, user, form):
    y, mo = (int(x) for x in form.get("month").split("-"))
    services.lock_month(db, user, y, mo)
    return back(f"/reports?month={y}-{mo:02d}", T("ล็อกเดือนแล้ว", "Month locked", user.lang))


@router.post("/reports/unlock")
@page
def reports_unlock(request, db, user, form):
    y, mo = (int(x) for x in form.get("month").split("-"))
    services.unlock_month(db, user, y, mo)
    return back(f"/reports?month={y}-{mo:02d}", T("ปลดล็อกแล้ว", "Month unlocked", user.lang))


# ---------------------------------------------------------------- personal
PCATS = ["salary", "dividend", "freelance", "other_income", "food", "transport", "housing", "insurance", "rmf_ssf",
         "donation", "health", "family", "other_expense"]


@router.get("/personal", response_class=HTMLResponse)
@router.post("/personal", response_class=HTMLResponse)
@page
def personal(request, db, user, form):
    owner_only(user)
    lang = user.lang
    if request.method == "POST":
        services.add_personal(db, user, date_or(form.get("date"), dt.date.today()), form.get("kind", "expense"), D(form.get("amount"), ZERO),
                              category=form.get("category", ""), note=form.get("note", ""), tax_deductible=bool(form.get("tax_deductible")),
                              receipt_path=save_upload(form.get("receipt"), "personal"), wht_amount=D(form.get("wht_amount"), ZERO))
        return back("/personal", T("บันทึกแล้ว", "Saved", lang))
    y = dt.date.today().year
    entries = db.scalars(select(m.PersonalEntry).where(m.PersonalEntry.owner_id == user.id).order_by(m.PersonalEntry.entry_date.desc())).all()
    yr = [e for e in entries if e.entry_date.year == y]
    inc = sum((e.amount for e in yr if e.kind == "income"), ZERO)
    exp = sum((e.amount for e in yr if e.kind == "expense"), ZERO)
    ded = sum((e.amount for e in yr if e.kind == "expense" and e.tax_deductible), ZERO)
    whtp = sum((e.wht_amount for e in yr), ZERO)
    est = tax.personal_income_tax(inc, ZERO, ded)
    months = {}
    for e in yr:
        k = e.entry_date.month
        a = months.setdefault(k, [ZERO, ZERO])
        a[0 if e.kind == "income" else 1] += e.amount
    receipts = db.scalars(select(m.ReceiptInbox).where(m.ReceiptInbox.personal.is_(True)).order_by(m.ReceiptInbox.id.desc()).limit(60)).all()
    return render(request, db, user, T("บัญชีส่วนตัว", "Personal finances", lang), [
        {"k": "html", "html": Markup(f'<div class="flash">{T("ส่วนนี้แยกจากบัญชีบริษัท เห็นได้เฉพาะเจ้าของ", "Kept separate from the company books. Only you can see this.", lang)}</div>')},
        {"k": "kpis", "items": [(T(f"รายรับ {y}", f"Income {y}", lang), baht(inc), "inc"), (T(f"รายจ่าย {y}", f"Spending {y}", lang), baht(exp), "exp"),
                                (T("คงเหลือ", "Net", lang), baht(inc - exp), ""), (T("ลดหย่อนได้", "Deductible", lang), baht(ded), ""),
                                (T("ภาษีบุคคลโดยประมาณ", "Est. personal income tax", lang), baht(est), "warn"),
                                (T("ภาษีถูกหักไว้แล้ว", "Tax already withheld", lang), baht(whtp), "")]},
        {"k": "table", "head": [T("เดือน", "Month", lang), T("รายรับ", "Income", lang), T("รายจ่าย", "Spending", lang)],
         "rows": [[calendar.month_abbr[k], baht(v[0]), baht(v[1])] for k, v in sorted(months.items())]},
        {"k": "form", "action": "/personal", "title": T("เพิ่มรายการ", "Add entry", lang), "fields": [
            {"name": "date", "label": T("วันที่", "Date", lang), "type": "date", "value": dt.date.today()},
            {"name": "kind", "label": T("ประเภท", "Kind", lang), "type": "select", "options": [("expense", T("รายจ่าย", "Expense", lang)), ("income", T("รายรับ", "Income", lang))]},
            {"name": "category", "label": T("หมวด", "Category", lang), "type": "select", "options": [(c, c) for c in PCATS]},
            {"name": "amount", "label": T("จำนวน", "Amount", lang), "type": "number"},
            {"name": "wht_amount", "label": T("ภาษีถูกหัก", "Tax withheld", lang), "type": "number"},
            {"name": "note", "label": T("หมายเหตุ", "Note", lang)},
            {"name": "tax_deductible", "label": T("ลดหย่อนภาษีได้", "Tax deductible", lang), "type": "checkbox"},
            {"name": "receipt", "label": T("ใบเสร็จ", "Receipt", lang), "type": "file"}], "submit": T("บันทึก", "Save", lang)},
        {"k": "table", "head": [T("วันที่", "Date", lang), T("ประเภท", "Kind", lang), T("หมวด", "Category", lang), T("จำนวน", "Amount", lang), T("หมายเหตุ", "Note", lang)],
         "rows": [[f"{e.entry_date:%d/%m/%Y}", e.kind, e.category, Markup(f'<span class="{"inc" if e.kind == "income" else "exp"}">{baht(e.amount)}</span>'), e.note] for e in entries[:200]]},
        {"k": "h", "text": T("ใบเสร็จส่วนตัว", "Personal receipts", lang)},
        {"k": "form", "action": "/inbox", "fields": [{"name": "files", "label": T("ไฟล์", "Files", lang), "type": "file", "multiple": True},
                                                     {"name": "personal", "label": "", "type": "hidden", "value": "1"}], "submit": T("อัปโหลด", "Upload", lang)},
        {"k": "html", "html": Markup('<div class="thumbs">' + "".join(f'<div class="card form">{thumb(r)}<p class="muted">{escape(r.original_name)}</p></div>' for r in receipts) + "</div>")}],
        "personal")


# ---------------------------------------------------------------- team & settings
@router.get("/team", response_class=HTMLResponse)
@page
def team(request, db, user, form):
    owner_only(user)
    lang = user.lang
    c = services.get_company(db)
    users = db.scalars(select(m.User).order_by(m.User.id)).all()
    role_opts = [(r, r) for r in m.ROLES]
    urows = []
    for u in users:
        ids = ", ".join(i.channel for i in u.identities) or "—"
        sel = "".join(f'<option {"selected" if r == u.role else ""}>{r}</option>' for r in m.ROLES)
        acts = Markup(f'<form class="inline" method="post" action="/team/user/{u.id}"><select name="role" style="max-width:130px">{sel}</select>'
                      f'<button class="btn" name="op" value="role">{T("เปลี่ยน", "Change", lang)}</button>'
                      f'<button class="btn" name="op" value="code">{T("รหัสใหม่", "New code", lang)}</button>'
                      f'<button class="btn" name="op" value="toggle">{T("ปิด/เปิด", "Deactivate/activate", lang)}</button></form>')
        urows.append([u.display_name, u.role, u.link_code or "", ids, "✓" if u.active else "✗", acts])
    groups = db.scalars(select(m.ChatGroup).order_by(m.ChatGroup.id)).all()
    grows = [[g.channel, g.name or g.external_id, g.purpose, "✓" if g.active else "✗",
              postbtn(f"/team/group/{g.id}", T("ปิด", "Deactivate", lang)) if g.active else ""] for g in groups]
    logs = db.scalars(select(m.AuditLog).order_by(m.AuditLog.id.desc()).limit(200)).all()
    cf = [{"name": f, "label": T(th, en, lang), "value": getattr(c, f)} for f, th, en in COMPANY_FIELDS]
    cf += [{"name": "vat_registered", "label": T("จด VAT", "VAT registered", lang), "type": "checkbox", "value": c.vat_registered},
           {"name": "vat_effective_date", "label": T("วันที่เริ่ม VAT", "VAT effective date", lang), "type": "date", "value": c.vat_effective_date or ""},
           {"name": "vat_rate", "label": "VAT %", "type": "number", "value": c.vat_rate},
           {"name": "default_wht_rate", "label": T("หัก ณ ที่จ่าย % เริ่มต้น", "Default WHT %", lang), "type": "number", "value": c.default_wht_rate},
           {"name": "payment_terms_days", "label": T("เครดิต (วัน)", "Payment terms (days)", lang), "type": "number", "value": c.payment_terms_days},
           {"name": "efile_extension_until", "label": T("ขยายเวลา e-Filing ถึง", "e-Filing extension until", lang), "type": "date", "value": c.efile_extension_until or ""},
           {"name": "entity_type", "label": T("ประเภทกิจการ", "Entity type", lang), "type": "select", "value": c.entity_type,
            "options": [("company", T("บริษัทจำกัด", "Company limited", lang)), ("individual", T("บุคคลธรรมดา", "Individual", lang))]},
           {"name": "paid_up_capital", "label": T("ทุนชำระแล้ว", "Paid-up capital", lang), "type": "number", "value": c.paid_up_capital},
           {"name": "max_seats", "label": T("จำนวนที่นั่งสูงสุด", "Max seats", lang), "type": "number", "value": c.max_seats},
           {"name": "auto_issue_receipts", "label": T("ออกใบเสร็จอัตโนมัติ", "Auto-issue receipts", lang), "type": "checkbox", "value": c.auto_issue_receipts},
           {"name": "has_payroll", "label": T("มีเงินเดือนพนักงาน", "Has payroll", lang), "type": "checkbox", "value": c.has_payroll},
           {"name": "pays_foreign_services", "label": T("จ่ายบริการต่างประเทศ", "Pays foreign services", lang), "type": "checkbox", "value": c.pays_foreign_services},
           {"name": "stamp", "label": T("ตราประทับ", "Company stamp", lang), "type": "file"},
           {"name": "logo", "label": T("โลโก้", "Logo", lang), "type": "file"}]
    return render(request, db, user, T("ทีมและตั้งค่า", "Team & settings", lang), [
        {"k": "kpis", "items": [(T("ที่นั่งที่ใช้", "Seats used", lang), f"{services.active_seat_count(db)}/{c.max_seats}", "")]},
        {"k": "table", "head": [T("ชื่อ", "Name", lang), T("บทบาท", "Role", lang), T("รหัสเชื่อม", "Link code", lang), T("แอปแชท", "Chat apps", lang), T("ใช้งาน", "Active", lang), ""], "rows": urows},
        {"k": "form", "action": "/team/add", "title": T("เพิ่มผู้ใช้", "Add user", lang), "fields": [
            {"name": "name", "label": T("ชื่อ", "Name", lang)}, {"name": "role", "label": T("บทบาท", "Role", lang), "type": "select", "options": role_opts, "value": "staff"},
            {"name": "lang", "label": T("ภาษา", "Language", lang), "type": "select", "options": [("th", "ไทย"), ("en", "English")]}],
         "submit": T("เพิ่ม", "Add", lang)},
        {"k": "h", "text": T("กลุ่มแชท", "Chat groups", lang)},
        {"k": "table", "head": [T("แอป", "App", lang), T("ชื่อ", "Name", lang), T("หน้าที่", "Purpose", lang), T("ใช้งาน", "Active", lang), ""], "rows": grows},
        {"k": "form", "action": "/team/company", "title": T("ข้อมูลบริษัท", "Company settings", lang), "fields": cf, "submit": T("บันทึก", "Save", lang)},
        {"k": "h", "text": T("บันทึกกิจกรรม", "Activity log", lang)},
        {"k": "table", "head": [T("เวลา", "When", lang), T("ผู้ใช้", "User", lang), T("การกระทำ", "Action", lang), T("รายละเอียด", "Detail", lang), T("ช่องทาง", "Source", lang)],
         "rows": [[f"{a.at:%d/%m/%Y %H:%M}", a.user.display_name if a.user else "", f"{a.action} {a.entity}#{a.entity_id or ''}", a.detail, a.source] for a in logs]}],
        "team")


@router.post("/team/add")
@page
def team_add(request, db, user, form):
    owner_only(user)
    u = services.add_user(db, user, (form.get("name") or "").strip() or "User", form.get("role", "staff"), lang=form.get("lang", "th"))
    return back("/team", T(f"เพิ่มแล้ว รหัสเชื่อม {u.link_code}", f"Added. Link code {u.link_code}", user.lang))


@router.post("/team/user/{uid}")
@page
def team_user(request, db, user, form, uid: int):
    owner_only(user)
    u = db.get(m.User, uid) or (_ for _ in ()).throw(NotFound())
    op = form.get("op")
    if op == "role" and form.get("role") in m.ROLES:
        if u.id == user.id and form.get("role") != m.OWNER:
            raise services.BookError("cannot_demote_self")
        u.role = form.get("role")
    elif op == "code":
        u.link_code = services.new_link_code()
    elif op == "toggle":
        if u.id == user.id:
            raise services.BookError("cannot_deactivate_self")
        if not u.active and services.active_seat_count(db) >= services.get_company(db).max_seats:
            raise services.BookError("no_seats")
        u.active = not u.active
    services.audit(db, user, f"user_{op}", "user", u.id)
    return back("/team", T("บันทึกแล้ว", "Saved", user.lang))


@router.post("/team/group/{gid}")
@page
def team_group(request, db, user, form, gid: int):
    owner_only(user)
    g = db.get(m.ChatGroup, gid) or (_ for _ in ()).throw(NotFound())
    g.active = False
    services.audit(db, user, "deactivate_group", "group", g.id)
    return back("/team", T("ปิดแล้ว", "Deactivated", user.lang))


@router.post("/team/company")
@page
def team_company(request, db, user, form):
    owner_only(user)
    services.require(user, "edit_settings")
    c = services.get_company(db)
    for f, _, _ in COMPANY_FIELDS:
        if form.get(f) is not None:
            setattr(c, f, str(form.get(f)).strip())
    c.vat_registered = bool(form.get("vat_registered"))
    c.vat_effective_date = date_or(form.get("vat_effective_date"))
    c.efile_extension_until = date_or(form.get("efile_extension_until"))
    for f in ("vat_rate", "default_wht_rate", "paid_up_capital"):
        if form.get(f):
            setattr(c, f, D(form.get(f)))
    for f in ("payment_terms_days", "max_seats"):
        if form.get(f):
            setattr(c, f, max(int(D(form.get(f))), 1))
    if c.max_seats < services.active_seat_count(db):
        raise services.BookError("no_seats")
    c.entity_type = form.get("entity_type") if form.get("entity_type") in ("company", "individual") else c.entity_type
    for f in ("auto_issue_receipts", "has_payroll", "pays_foreign_services"):
        setattr(c, f, bool(form.get(f)))
    for f, attr in (("stamp", "stamp_path"), ("logo", "logo_path")):
        rel = save_upload(form.get(f), "company")
        if rel:
            setattr(c, attr, rel)
    services.audit(db, user, "edit_company", "company", 1)
    return back("/team", T("บันทึกแล้ว", "Saved", user.lang))
