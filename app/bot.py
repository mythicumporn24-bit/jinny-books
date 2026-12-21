"""จินนี่ / Jinny: the chat assistant, shared by every messaging app (LINE, Telegram, Discord, WhatsApp, email).
Works with plain commands and buttons; Claude is an optional add-on."""
from __future__ import annotations

import datetime as dt
import logging
import re
import uuid
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import channels
from . import models as m
from . import reports
from . import services as svc
from .channels import base as line
from .config import settings
from .i18n import HELP, t
from .money import D, fmt, parse_date

log = logging.getLogger(__name__)

COMMANDS = {
    "help": ["help", "ช่วย", "วิธีใช้", "คำสั่ง", "?"],
    "link": ["link", "ลิงก์", "เชื่อม"],
    "register": ["register", "ลงทะเบียน"],
    "lang": ["lang", "ภาษา", "language"],
    "quote": ["quote", "qt", "ใบเสนอราคา", "เสนอราคา"],
    "invoice": ["invoice", "inv", "ใบแจ้งหนี้", "วางบิล"],
    "paid": ["paid", "pay", "รับเงิน", "จ่ายแล้ว", "โอนแล้ว"],
    "got50": ["got50", "ได้50", "ได้ทวิ", "รับ50"],
    "missing50": ["missing50", "ทวิค้าง", "ค้าง50", "50ค้าง"],
    "ask50": ["ask50", "ขอ50", "ขอทวิ"],
    "expense": ["expense", "exp", "ค่าใช้จ่าย", "จ่าย"],
    "income": ["income", "รายได้อื่น", "รายได้"],
    "owed": ["owed", "ค้างจ่าย", "ใครค้าง", "ลูกหนี้"],
    "client": ["client", "ลูกค้า"],
    "job": ["job", "งาน"],
    "jobs": ["jobs", "งานทั้งหมด"],
    "drafts": ["drafts", "ร่าง"],
    "confirm": ["confirm", "ยืนยัน"],
    "summary": ["summary", "สรุป"],
    "vat": ["vat", "ภาษี"],
    "report": ["report", "รายงาน"],
    "login": ["login", "เข้าระบบ", "เว็บ", "app", "แอป"],
    "convert": ["convert", "แปลง", "ทำใบแจ้งหนี้"],
    "inbox": ["inbox", "ใบเสร็จ", "receipts"],
    "me": ["me", "ส่วนตัว", "personal"],
    "schedule": ["schedule", "งวด", "แบ่งจ่าย", "มัดจำ", "deposit"],
    "month": ["month", "เดือนนี้", "cash", "เงินเข้า"],
}
ALIASES = {alias.lower(): cmd for cmd, aliases in COMMANDS.items() for alias in aliases}

CATEGORY_WORDS = {
    "production": ["production", "ผลิต", "ถ่ายทำ", "studio", "สตูดิโอ"],
    "freelancer": ["freelancer", "freelance", "ฟรีแลนซ์", "editor", "ตัดต่อ", "ช่างภาพ", "photographer"],
    "equipment": ["equipment", "อุปกรณ์", "กล้อง", "camera", "ไฟ"],
    "software": ["software", "ซอฟต์แวร์", "app", "subscription", "adobe", "canva", "capcut"],
    "travel": ["travel", "เดินทาง", "grab", "taxi", "แท็กซี่", "bts", "น้ำมัน", "fuel", "ทางด่วน", "flight", "ตั๋ว"],
    "props": ["props", "พร็อพ", "ฉาก", "ชุด", "costume", "makeup", "แต่งหน้า"],
    "marketing": ["marketing", "ads", "โฆษณา", "boost"],
    "office": ["office", "สำนักงาน", "เครื่องเขียน", "ค่าเช่า", "rent", "internet", "ไฟฟ้า"],
    "salary": ["salary", "เงินเดือน"],
    "professional_fees": ["accounting", "บัญชี", "audit", "ทนาย", "lawyer", "ค่าทำบัญชี"],
    "bank_fees": ["bank", "ธนาคาร", "ค่าธรรมเนียม", "fee"],
}


def _cat_from_word(word: str) -> str | None:
    w = word.lower()
    if w in m.EXPENSE_CATEGORIES:
        return w
    for cat, words in CATEGORY_WORDS.items():
        if any(x in w for x in words):
            return cat
    return None


class Ctx:
    """One incoming event from any messaging app."""

    def __init__(self, db: Session, channel: str, external_user_id: str | None, chat_id: str | None,
                 is_private: bool, private_chat_id: str | None = None):
        self.db = db
        self.channel = channel
        self.external_user_id = external_user_id
        self.chat_id = chat_id
        self._is_private = is_private
        self.private_chat_id = private_chat_id or (chat_id if is_private else None)
        self.user = svc.user_by_identity(db, channel, external_user_id)
        self.group = None
        if not is_private and chat_id:
            self.group = db.scalar(select(m.ChatGroup).where(m.ChatGroup.channel == channel,
                                                             m.ChatGroup.external_id == chat_id,
                                                             m.ChatGroup.active.is_(True)))
        self.lang = self.user.lang if self.user else (self.group.lang if self.group else "th")
        self.out: list[dict] = []
        if self.user and self.private_chat_id:
            ident = self.user.identity(channel)
            if ident and not ident.private_chat_id:
                ident.private_chat_id = self.private_chat_id

    @property
    def is_private(self) -> bool:
        return self._is_private

    @property
    def group_id(self) -> str | None:
        """Where a record came from, as channel:chat (None for private chats)."""
        return None if self._is_private or not self.chat_id else f"{self.channel}:{self.chat_id}"

    @property
    def source(self) -> str:
        return f"{self.channel}:{self.group.purpose}" if self.group else f"{self.channel}:1:1"

    def say(self, key_or_text: str, **kw) -> None:
        self.out.append(line.text(t(key_or_text, self.lang, **kw)))

    def send(self, msg: dict) -> None:
        self.out.append(msg)


def push_to_origin(origin: str | None, msgs: list[dict]) -> None:
    """origin = 'channel:chat_id' as stored on records."""
    if not origin or ":" not in origin:
        return
    ch, chat = origin.split(":", 1)
    try:
        channels.get(ch).push(chat, msgs)
    except Exception:  # noqa: BLE001
        log.exception("push to origin failed")


# ---------------------------------------------------------------------------
# Entry points called by the channel adapters
def on_join(ctx: Ctx) -> None:
    if not ctx.group:
        ctx.say("bot_group_not_registered")


def on_follow(ctx: Ctx) -> None:
    if ctx.user:
        ctx.say("bot_linked", name=ctx.user.display_name, role=t(f"role_{ctx.user.role}", ctx.lang))
    else:
        ctx.say(f"สวัสดี ฉันคือ{settings.bot_name_th} ผู้ช่วยบัญชี\nHi, I'm {settings.bot_name_en}, the bookkeeping "
                f"assistant.\n\n" + t("bot_unknown_user", "th") + "\n" + t("bot_unknown_user", "en"))


def strip_address(ctx: Ctx, text: str) -> str | None:
    """Return the command text if the bot is being addressed, else None."""
    text = text.strip()
    if ctx.is_private:
        return text
    for name in (settings.bot_name_th, settings.bot_name_en, "@" + settings.bot_name_en, "@" + settings.bot_name_th):
        if text.lower().startswith(name.lower()):
            return text[len(name):].lstrip(" ,:").strip()
    if text.startswith("/"):
        return text
    return None


def on_text(ctx: Ctx, text: str, addressed: bool = False) -> None:
    """addressed=True when the adapter already knows the bot was mentioned / slash-commanded."""
    text = text.strip() if addressed else strip_address(ctx, text)
    if text is None:
        return
    text = text.lstrip("/").strip()
    if ctx.user and text.lower().split("@")[0] in ("start",):
        text = "help"
    if not text:
        ctx.send(line.text(HELP[ctx.lang]))
        return
    head, _, rest = text.partition(" ")
    cmd = ALIASES.get(head.lower().split("@")[0])
    rest = rest.strip()
    if cmd == "link":
        return cmd_link(ctx, rest)
    if not ctx.user:
        ctx.say("bot_unknown_user")
        return
    if ctx.chat_id and not ctx.is_private and not ctx.group and cmd != "register":
        ctx.say("bot_group_not_registered")
        return
    if cmd is None:
        from . import ai
        if ai.enabled():
            return ai.handle_free_text(ctx, text)
        ctx.say("bot_unknown_command")
        return
    handler = globals().get(f"cmd_{cmd}")
    try:
        handler(ctx, rest)
    except svc.PermissionDenied:
        ctx.say("bot_no_permission")
    except svc.BookError as e:
        _book_error(ctx, e)


def _book_error(ctx: Ctx, e: Exception) -> None:
    code = str(e)
    if code.startswith("month_locked"):
        ctx.say("bot_month_locked")
    elif code in ERROR_KEYS:
        ctx.say(ERROR_KEYS[code])
    else:
        ctx.say("bot_error", err=code)


ERROR_KEYS = {
    "client_tax_id_required": "err_client_tax_id",
    "vat_started_reissue_invoice": "err_vat_started",
    "draft_receipts_in_month": "err_draft_receipts",
}


# ---------------------------------------------------------------------------
# Commands
def cmd_help(ctx: Ctx, rest: str) -> None:
    ctx.send(line.text(HELP[ctx.lang]))


def cmd_link(ctx: Ctx, rest: str) -> None:
    code = re.sub(r"\D", "", rest)
    u = svc.link_account(ctx.db, code, ctx.channel, ctx.external_user_id, ctx.private_chat_id or "") \
        if ctx.external_user_id else None
    if not u:
        ctx.say("bot_bad_code")
        return
    ctx.user = u
    ctx.lang = u.lang
    ctx.say("bot_linked", name=u.display_name, role=t(f"role_{u.role}", u.lang))
    ctx.send(line.text(HELP[u.lang]))


def cmd_register(ctx: Ctx, rest: str) -> None:
    svc.require(ctx.user, "register_group")
    if ctx.is_private or not ctx.chat_id:
        ctx.say("bot_error", err="group only")
        return
    purpose = rest.strip().lower() or "jobs"
    thai = {"งาน": "jobs", "บัญชี": "accounting", "สรุป": "summary", "พนักงาน": "staff"}
    purpose = thai.get(purpose, purpose)
    if purpose not in m.GROUP_PURPOSES:
        ctx.say("bot_error", err="jobs | accounting | summary | staff")
        return
    g = ctx.db.scalar(select(m.ChatGroup).where(m.ChatGroup.channel == ctx.channel,
                                                m.ChatGroup.external_id == ctx.chat_id))
    if g is None:
        g = m.ChatGroup(channel=ctx.channel, external_id=ctx.chat_id, purpose=purpose, lang=ctx.lang)
        ctx.db.add(g)
    g.purpose, g.active = purpose, True
    ctx.group = g
    svc.audit(ctx.db, ctx.user, "register_group", "group", None, purpose, ctx.source)
    ctx.say("bot_group_registered", purpose=purpose)


def cmd_lang(ctx: Ctx, rest: str) -> None:
    lang = "en" if rest.strip().lower().startswith(("en", "อัง")) else "th"
    ctx.user.lang = lang
    ctx.lang = lang
    ctx.say("bot_lang_set")


def _pick_client(ctx: Ctx, q: str) -> m.Client | None:
    found = svc.find_client(ctx.db, q)
    if not found:
        ctx.say("bot_client_not_found", q=q)
        return None
    if len(found) > 1:
        ctx.say("bot_client_many", names=", ".join(c.name for c in found[:6]))
        return None
    return found[0]


def _parse_amount(s: str) -> Decimal | None:
    s = s.strip().lower().replace(",", "").replace("฿", "").replace("บาท", "").replace("thb", "")
    mult = Decimal(1)
    if s.endswith("k"):
        s, mult = s[:-1], Decimal(1000)
    try:
        return D(s) * mult
    except (InvalidOperation, ValueError):
        return None


def _parse_rate(s: str) -> Decimal | None:
    mt = re.fullmatch(r"(?:wht)?\s*(\d+(?:\.\d+)?)\s*%?", s.strip().lower())
    return D(mt.group(1)) if mt else None


def _parse_lines(desc: str, amount: str) -> list[tuple[str, Decimal, Decimal]]:
    """'2 Reels; 1 TikTok' + '60000'  or  'Reels=40000; TikTok=20000'."""
    items = [x.strip() for x in re.split(r"[;\n]", desc) if x.strip()]
    lines = []
    if all("=" in x for x in items) and items:
        for x in items:
            d, _, a = x.rpartition("=")
            val = _parse_amount(a)
            if val is None:
                raise svc.BookError(f"bad_amount:{a}")
            lines.append((d.strip(), Decimal(1), val))
        return lines
    val = _parse_amount(amount)
    if val is None or val <= 0:
        raise svc.BookError(f"bad_amount:{amount}")
    return [("\n".join(items) or "-", Decimal(1), val)]


def _draft_doc(ctx: Ctx, rest: str, doc_type: str) -> None:
    svc.require(ctx.user, "draft_doc")
    parts = [p.strip() for p in rest.split("|")]
    if len(parts) < 2:
        ctx.send(line.text(HELP[ctx.lang]))
        return
    c = _pick_client(ctx, parts[0])
    if not c:
        return
    amount = parts[2] if len(parts) > 2 else ""
    wht = _parse_rate(parts[3]) if len(parts) > 3 else None
    lines = _parse_lines(parts[1], amount)
    doc = svc.create_document(ctx.db, ctx.user, doc_type, c, lines, wht_rate=wht, source=ctx.source,
                              source_group_id=ctx.group_id)
    if doc_type == m.INV and len(parts) > 4 and parts[4]:
        svc.set_schedule(ctx.db, ctx.user, doc, parse_schedule(parts[4]))
    send_draft_card(ctx, doc)


def send_draft_card(ctx: Ctx, doc: m.Document) -> None:
    lang = ctx.lang
    body = t("bot_draft_ready", lang, doc=t(f"doc_{doc.doc_type}", lang), client=doc.client.name,
             sub=fmt(doc.subtotal), vat=fmt(doc.vat_amount), total=fmt(doc.total), wht=fmt(doc.wht_amount),
             net=fmt(doc.net_expected)).split("\n")
    buttons = [(t("bot_confirm_btn", lang), f"confirm:{doc.id}"), (t("bot_discard_btn", lang), f"discard:{doc.id}")]
    from .web_links import pdf_link
    ctx.send(line.card(doc.label, body, buttons, link=(t("download_pdf", lang), pdf_link(doc))))
    # If the owner isn't in this chat, send the card to the owner privately too
    if ctx.user.role != m.OWNER:
        for owner in ctx.db.scalars(select(m.User).where(m.User.role == m.OWNER, m.User.active.is_(True))):
            olang = owner.lang
            obody = t("bot_draft_ready", olang, doc=t(f"doc_{doc.doc_type}", olang), client=doc.client.name,
                      sub=fmt(doc.subtotal), vat=fmt(doc.vat_amount), total=fmt(doc.total),
                      wht=fmt(doc.wht_amount), net=fmt(doc.net_expected)).split("\n")
            channels.push_to_user(owner, [line.card(f"{doc.label} · {ctx.user.display_name}", obody,
                                  [(t("bot_confirm_btn", olang), f"confirm:{doc.id}"),
                                   (t("bot_discard_btn", olang), f"discard:{doc.id}")],
                                  link=(t("download_pdf", olang), pdf_link(doc)))])


def parse_schedule(text: str) -> list[tuple[str, Decimal | None, Decimal | None, dt.date | None]]:
    """'50% 15/01/2027, 50% 28/02/2027'  or  '30000 now, 77000 31/03/2027'."""
    items = []
    for i, chunk in enumerate(x.strip() for x in re.split(r"[,;\n]", text) if x.strip()):
        pct = amt = due = None
        words = []
        for tok in chunk.split():
            low = tok.lower()
            if tok.endswith("%") and _parse_amount(tok[:-1]) is not None:
                pct = _parse_amount(tok[:-1])
            elif low in ("now", "today", "วันนี้", "ทันที"):
                due = dt.date.today()
            elif parse_date(tok) and ("/" in tok or "-" in tok):
                due = parse_date(tok)
            elif _parse_amount(tok) is not None and re.fullmatch(r"[\d,\.]+k?", low):
                amt = _parse_amount(tok)
            else:
                words.append(tok)
        label = " ".join(words) or ("มัดจำ / Deposit" if i == 0 else f"งวดที่ {i + 1} / Instalment {i + 1}")
        items.append((label, pct, amt, due))
    return items


def cmd_schedule(ctx: Ctx, rest: str) -> None:
    head, _, sched = rest.partition(" ")
    inv = svc.find_document(ctx.db, head)
    if not inv or inv.doc_type != m.INV:
        ctx.say("bot_doc_not_found", q=head)
        return
    rows = svc.set_schedule(ctx.db, ctx.user, inv, parse_schedule(sched))
    ctx.say("bot_schedule_set", inv=inv.label,
            rows="\n".join(f"• {r.label}: {fmt(r.amount)} — {r.due_date:%d/%m/%Y}" for r in rows))


def cmd_month(ctx: Ctx, rest: str) -> None:
    """Money received this month and what is still expected."""
    today = dt.date.today()
    y, mo = today.year, today.month
    d = parse_date("01/" + rest.strip()) if rest.strip() else None
    if d:
        y, mo = d.year, d.month
    cf = reports.month_cashflow(ctx.db, y, mo, today)
    lines = [f"{t('cash_this_month', ctx.lang)}: {fmt(cf['received_total'])}"]
    for p in cf["received"][:10]:
        lines.append(f"  ✓ {p.received_date:%d/%m} {p.client.name} {fmt(p.amount_received)}")
    lines.append(f"{t('still_expected_this_month', ctx.lang)}: {fmt(cf['expected_total'])}")
    for r in cf["expected"][:10]:
        lines.append(f"  • {r['due_date']:%d/%m} {r['client'].name} {r['label']} {fmt(r['remaining_cash'])}"
                     + (" ⚠️" if r["due_date"] < today else ""))
    if cf["overdue_before_total"]:
        lines.append(f"⚠️ {t('overdue', ctx.lang)}: {fmt(cf['overdue_before_total'])}")
    ctx.send(line.text("\n".join(lines)))


def cmd_quote(ctx: Ctx, rest: str) -> None:
    _draft_doc(ctx, rest, m.QT)


def cmd_invoice(ctx: Ctx, rest: str) -> None:
    _draft_doc(ctx, rest, m.INV)


def cmd_confirm(ctx: Ctx, rest: str) -> None:
    doc = svc.find_document(ctx.db, rest)
    if not doc:
        ctx.say("bot_doc_not_found", q=rest)
        return
    _confirm(ctx, doc)


def _confirm(ctx: Ctx, doc: m.Document) -> None:
    svc.confirm_document(ctx.db, ctx.user, doc, source=ctx.source)
    from .web_links import pdf_link
    ctx.send(line.card(t("bot_issued", ctx.lang, doc=t(f"doc_{doc.doc_type}", ctx.lang), number=doc.number),
                       [doc.client.name, f"{t('total', ctx.lang)} {fmt(doc.total)}"],
                       link=(t("download_pdf", ctx.lang), pdf_link(doc))))
    # tell the chat the draft came from, if different
    if doc.source_group_id and doc.source_group_id != ctx.group_id:
        push_to_origin(doc.source_group_id, [line.text(t("bot_issued", ctx.lang, doc=t(f"doc_{doc.doc_type}", ctx.lang),
                                                    number=doc.number) + f"\n{pdf_link(doc)}")])


def cmd_drafts(ctx: Ctx, rest: str) -> None:
    drafts = ctx.db.scalars(select(m.Document).where(m.Document.status == "draft").order_by(m.Document.id)).all()
    if not drafts:
        ctx.say("bot_nothing")
        return
    for d in drafts[:5]:
        send_draft_card(ctx, d) if ctx.user.role == m.OWNER else ctx.send(
            line.text(f"{d.label} {d.client.name} {fmt(d.total)}"))
    if len(drafts) > 5:
        ctx.send(line.text(f"+{len(drafts) - 5}"))


def cmd_paid(ctx: Ctx, rest: str, slip_path: str = "") -> None:
    tokens = rest.split()
    if len(tokens) < 2:
        ctx.say("bot_slip_which")
        return
    inv = svc.find_document(ctx.db, tokens[0])
    if not inv or inv.doc_type != m.INV:
        ctx.say("bot_doc_not_found", q=tokens[0])
        return
    cash = _parse_amount(tokens[1])
    rate = None
    when = None
    for tok in tokens[2:]:
        if _parse_rate(tok) is not None and "%" in tok or tok.lower().startswith("wht"):
            rate = _parse_rate(tok)
        elif parse_date(tok):
            when = parse_date(tok)
    _record_payment(ctx, inv, cash, rate, when, slip_path)


def _record_payment(ctx: Ctx, inv: m.Document, cash, rate=None, when=None, slip_path: str = "") -> None:
    p = svc.record_payment(ctx.db, ctx.user, inv, cash, when, wht_rate=rate, slip_path=slip_path,
                           source=ctx.source, source_group_id=ctx.group_id)
    tawi = t("bot_tawi_needed", ctx.lang) if p.tawi50_status == "pending" else ""
    ctx.say("bot_payment_saved", cash=fmt(p.amount_received), client=inv.client.name, inv=inv.number,
            wht=fmt(p.wht_amount), rate=f"{p.wht_rate:g}", balance=fmt(svc.invoice_balance(ctx.db, inv)), tawi=tawi)
    if p.receipt:
        if ctx.user.role == m.OWNER:
            send_draft_card(ctx, p.receipt)
        else:
            ctx.say("bot_receipt_drafted")
            send_draft_card(ctx, p.receipt)


def cmd_got50(ctx: Ctx, rest: str, path: str = "") -> None:
    pending = svc.missing_tawi50(ctx.db)
    q = rest.strip()
    doc = svc.find_document(ctx.db, q) if q else None
    matches = [p for p in pending if (doc and p.invoice_id == doc.id)
               or (not doc and q and q.lower() in p.client.name.lower())]
    if len(matches) != 1:
        if not pending:
            ctx.say("bot_nothing")
            return
        ctx.send(line.text(t("bot_tawi_which", ctx.lang), [
            (f"{p.client.name[:12]} {fmt(p.wht_amount, False)}", f"t50:{p.id}:") for p in (matches or pending)[:13]]))
        return
    svc.mark_tawi50(ctx.db, ctx.user, matches[0], path=path, source=ctx.source)
    ctx.say("bot_tawi_marked", client=matches[0].client.name)


def cmd_missing50(ctx: Ctx, rest: str) -> None:
    pending = svc.missing_tawi50(ctx.db)
    if not pending:
        ctx.say("bot_nothing")
        return
    today = dt.date.today()
    lines = [f"• {p.client.name} — {p.invoice.number if p.invoice else ''} {fmt(p.wht_amount)} "
             f"({(today - p.received_date).days}d)" for p in pending]
    ctx.send(line.text(t("missing_50", ctx.lang) + "\n" + "\n".join(lines)))


def cmd_ask50(ctx: Ctx, rest: str) -> None:
    pending = svc.missing_tawi50(ctx.db)
    doc = svc.find_document(ctx.db, rest) if rest else None
    targets = [p for p in pending if not doc or p.invoice_id == doc.id]
    if not targets:
        ctx.say("bot_nothing")
        return
    company = svc.get_company(ctx.db)
    for p in targets[:4]:
        ctx.send(line.text(reports.tawi50_request_text(p, company)))
        p.tawi50_last_reminded = dt.date.today()


def cmd_expense(ctx: Ctx, rest: str, receipt_path: str = "") -> None:
    svc.require(ctx.user, "add_expense")
    tokens = rest.split()
    amount = None
    vat_included = False
    category = None
    wht = Decimal(0)
    payee = "company"
    when = None
    vendor_words = []
    tax_id = ""
    for tok in tokens:
        low = tok.lower()
        if amount is None and _parse_amount(tok) is not None and re.fullmatch(r"[\d,\.]+k?", low):
            amount = _parse_amount(tok)
        elif low in ("vat", "+vat", "รวมvat", "มีvat"):
            vat_included = True
        elif re.fullmatch(r"wht\d+(\.\d+)?%?", low):
            wht = _parse_rate(low[3:]) or Decimal(0)
        elif low in ("person", "individual", "บุคคล"):
            payee = "individual"
        elif re.fullmatch(r"\d{13}", tok):
            tax_id = tok
        elif parse_date(tok) and ("/" in tok or "-" in tok):
            when = parse_date(tok)
        elif category is None and _cat_from_word(low):
            category = _cat_from_word(low)
            vendor_words.append(tok)
        else:
            vendor_words.append(tok)
    if amount is None:
        ctx.send(line.text(HELP[ctx.lang]))
        return
    inbox_id = None
    if not receipt_path:
        item = _recent_inbox_item(ctx)
        if item:
            inbox_id = item.id
        else:
            receipt_path = _take_recent_upload(ctx, "receipt")
    vendor = " ".join(vendor_words) or "-"
    e = svc.add_expense(ctx.db, ctx.user, when or dt.date.today(), vendor, amount, vat_included=vat_included,
                        category=category or "other", vendor_tax_id=tax_id, wht_rate=wht, payee_type=payee,
                        receipt_path=receipt_path, source=ctx.source, source_group_id=ctx.group_id,
                        receipt_inbox_id=inbox_id)
    ctx.say("bot_expense_saved", vendor=e.vendor, total=fmt(e.total), cat=t(f"cat_{e.category}", ctx.lang))
    if e.vat_amount > 0 and not e.input_vat_claimable:
        ctx.send(line.text("ℹ️ " + t("vat_without_tax_invoice", ctx.lang)))


def cmd_income(ctx: Ctx, rest: str) -> None:
    tokens = rest.split()
    if not tokens:
        ctx.send(line.text(HELP[ctx.lang]))
        return
    amount = _parse_amount(tokens[0])
    if amount is None:
        ctx.say("bot_error", err="amount")
        return
    oi = svc.add_other_income(ctx.db, ctx.user, dt.date.today(), " ".join(tokens[1:]) or "-", amount)
    ctx.send(line.text(f"✅ {t('other_income', ctx.lang)} {oi.source} {fmt(oi.amount)}"))


def cmd_owed(ctx: Ctx, rest: str) -> None:
    rows = reports.aging(ctx.db)
    if not rows:
        ctx.say("bot_nothing")
        return
    lines = [f"• {a['invoice'].client.name} {a['invoice'].number} {fmt(a['balance'])}"
             + (f" ⚠️ {a['days_overdue']} {t('days_late', ctx.lang)}" if a["days_overdue"] else "") for a in rows]
    total = sum((a["balance"] for a in rows), Decimal(0))
    ctx.send(line.text(f"{t('bot_open_invoices', ctx.lang)}: {fmt(total)}\n" + "\n".join(lines)))


def cmd_client(ctx: Ctx, rest: str) -> None:
    parts = [p.strip() for p in rest.split("|")]
    if not parts or not parts[0]:
        ctx.send(line.text(HELP[ctx.lang]))
        return
    fields = {}
    if len(parts) > 1 and parts[1]:
        fields["tax_id"] = parts[1]
    if len(parts) > 2 and parts[2]:
        fields["address"] = parts[2]
    if len(parts) > 3 and parts[3]:
        fields["email"] = parts[3]
    c = svc.upsert_client(ctx.db, ctx.user, parts[0], **fields)
    ctx.say("bot_client_saved", name=c.name)


def cmd_job(ctx: Ctx, rest: str) -> None:
    svc.require(ctx.user, "manage_jobs")
    parts = [p.strip() for p in rest.split("|")]
    if len(parts) < 2:
        ctx.send(line.text(HELP[ctx.lang]))
        return
    c = _pick_client(ctx, parts[0])
    if not c:
        return
    job = m.Job(client_id=c.id, title=parts[1], created_by_id=ctx.user.id,
                posting_date=parse_date(parts[2]) if len(parts) > 2 else None,
                fee=_parse_amount(parts[3]) or Decimal(0) if len(parts) > 3 else Decimal(0))
    ctx.db.add(job)
    ctx.db.flush()
    svc.audit(ctx.db, ctx.user, "add_job", "job", job.id, job.title, ctx.source)
    ctx.send(line.text(f"✅ {t('jobs', ctx.lang)}: {c.name} — {job.title}"
                       + (f" ({job.posting_date:%d/%m/%Y})" if job.posting_date else "")))


def cmd_jobs(ctx: Ctx, rest: str) -> None:
    jobs = ctx.db.scalars(select(m.Job).where(m.Job.status.in_(["lead", "confirmed", "posted"]))
                          .order_by(m.Job.posting_date)).all()
    if not jobs:
        ctx.say("bot_nothing")
        return
    ctx.send(line.text("\n".join(f"• {(j.posting_date.strftime('%d/%m') + ' ') if j.posting_date else ''}"
                                 f"{j.client.name}: {j.title} [{j.status}]" for j in jobs[:20])))


def cmd_convert(ctx: Ctx, rest: str) -> None:
    doc = svc.find_document(ctx.db, rest)
    if not doc or doc.doc_type != m.QT:
        ctx.say("bot_doc_not_found", q=rest)
        return
    inv = svc.convert_quote(ctx.db, ctx.user, doc)
    send_draft_card(ctx, inv)


def cmd_inbox(ctx: Ctx, rest: str) -> None:
    items = ctx.db.scalars(select(m.ReceiptInbox).where(m.ReceiptInbox.status == "new",
                                                        m.ReceiptInbox.personal.is_(False))).all()
    from .web_links import page_link
    ctx.send(line.card(f"{t('receipt_inbox', ctx.lang)}: {len(items)}",
                       [f"#{i.id} {i.created_at:%d/%m} {i.uploaded_by.display_name if i.uploaded_by else ''}"
                        for i in items[:10]] or ["-"], link=(t("open_app", ctx.lang), page_link("inbox"))))


def cmd_me(ctx: Ctx, rest: str) -> None:
    """Owner's personal book, private chat only: /me 250 food lunch  |  /me +50000 salary"""
    svc.require_owner(ctx.user)
    if not ctx.is_private:
        ctx.say("bot_owner_only_here")
        return
    tokens = rest.split()
    if not tokens:
        today = dt.date.today()
        rows = ctx.db.scalars(select(m.PersonalEntry).where(m.PersonalEntry.owner_id == ctx.user.id,
                                                             m.PersonalEntry.entry_date >= today.replace(day=1))).all()
        inc = sum((r.amount for r in rows if r.kind == "income"), Decimal(0))
        exp = sum((r.amount for r in rows if r.kind == "expense"), Decimal(0))
        ctx.send(line.text(f"{t('personal', ctx.lang)} — {t('this_month', ctx.lang)}\n"
                           f"• {t('income', ctx.lang)}: {fmt(inc)}\n• {t('expenses', ctx.lang)}: {fmt(exp)}\n"
                           f"• {t('balance_left', ctx.lang)}: {fmt(inc - exp)}"))
        return
    first = tokens[0]
    kind = "income" if first.startswith("+") else "expense"
    amount = _parse_amount(first.lstrip("+-"))
    if amount is None:
        ctx.say("bot_error", err="amount")
        return
    category = ""
    note_words = []
    for tok in tokens[1:]:
        if not category and tok.lower() in m.PERSONAL_CATEGORIES:
            category = tok.lower()
        else:
            note_words.append(tok)
    if not category:
        category = _personal_cat(" ".join(note_words), kind)
    e = svc.add_personal(ctx.db, ctx.user, dt.date.today(), kind, amount, category, " ".join(note_words))
    ctx.send(line.text(f"✅ {t('personal', ctx.lang)}: {'+' if kind == 'income' else '-'}{fmt(e.amount)} "
                       f"({t('pcat_' + e.category, ctx.lang)})"))


PERSONAL_WORDS = {
    "food": ["food", "อาหาร", "กิน", "ข้าว", "lunch", "dinner", "กาแฟ", "coffee"],
    "transport": ["grab", "taxi", "bts", "mrt", "น้ำมัน", "รถ", "fuel"],
    "home": ["rent", "ค่าเช่า", "บ้าน", "คอนโด", "ไฟ", "น้ำ", "internet"],
    "shopping": ["shopping", "ช้อป", "เสื้อ", "ของ"],
    "health": ["health", "หมอ", "ยา", "gym", "ฟิตเนส", "hospital"],
    "insurance": ["insurance", "ประกัน"],
    "family": ["family", "พ่อ", "แม่", "ครอบครัว"],
    "travel": ["travel", "เที่ยว", "hotel", "โรงแรม", "flight"],
    "savings": ["save", "ออม", "rmf", "ssf", "thaiesg", "ลงทุน"],
    "salary_from_company": ["salary", "เงินเดือน"],
    "dividend": ["dividend", "ปันผล"],
}


def _personal_cat(text: str, kind: str) -> str:
    low = text.lower()
    for cat, words in PERSONAL_WORDS.items():
        if any(w in low for w in words):
            if (kind == "income") == (cat in ("salary_from_company", "dividend", "personal_brand", "investment")):
                return cat
    return "other_income" if kind == "income" else "other_expense"


def _recent_inbox_item(ctx: Ctx):
    since = m.now() - dt.timedelta(hours=2)
    return ctx.db.scalar(select(m.ReceiptInbox).where(
        m.ReceiptInbox.uploaded_by_id == ctx.user.id, m.ReceiptInbox.status == "new",
        m.ReceiptInbox.personal.is_(False), m.ReceiptInbox.created_at >= since).order_by(m.ReceiptInbox.id.desc()))


def cmd_summary(ctx: Ctx, rest: str) -> None:
    svc.require(ctx.user, "view_finance")
    if not ctx.is_private:
        ctx.say("bot_owner_only_here")
        return
    today = dt.date.today()
    s = reports.summarize(ctx.db, today.replace(day=1), today)
    ctx.send(line.text(f"{t('this_month', ctx.lang)}\n"
                       f"• {t('revenue', ctx.lang)}: {fmt(s.revenue)}\n• {t('expenses', ctx.lang)}: {fmt(s.expenses)}\n"
                       f"• {t('profit', ctx.lang)}: {fmt(s.profit)}\n• {t('cash_in', ctx.lang)}: {fmt(s.cash_in)}\n"
                       f"• {t('vat_payable', ctx.lang)}: {fmt(s.vat_payable)}"))


def cmd_vat(ctx: Ctx, rest: str) -> None:
    svc.require(ctx.user, "view_finance")
    if not (ctx.is_private or (ctx.group and ctx.group.purpose == "accounting")):
        ctx.say("bot_owner_only_here")
        return
    today = dt.date.today()
    s = reports.summarize(ctx.db, today.replace(day=1), today)
    ctx.send(line.text(f"{t('output_vat', ctx.lang)}: {fmt(s.output_vat)}\n{t('input_vat', ctx.lang)}: "
                       f"{fmt(s.input_vat)}\n{t('vat_payable', ctx.lang)}: {fmt(s.vat_payable)}\n\n"
                       + t("estimate_note", ctx.lang)))


def cmd_report(ctx: Ctx, rest: str) -> None:
    role = ctx.user.role
    if role == m.OWNER:
        if not ctx.is_private:
            ctx.say("bot_owner_only_here")
            return
        ctx.send(line.text(reports.owner_weekly_report(ctx.db, ctx.lang)))
    elif role == m.ACCOUNTANT:
        ctx.send(line.text(reports.accountant_weekly_report(ctx.db, ctx.lang)))
    else:
        ctx.send(line.text(reports.staff_weekly_report(ctx.db, ctx.lang)))


def cmd_login(ctx: Ctx, rest: str) -> None:
    from .web_links import login_link
    if not ctx.is_private:
        channels.push_to_user(ctx.user, [line.text(t("bot_login_link", ctx.lang, url=login_link(ctx.user)))])
        return
    ctx.say("bot_login_link", url=login_link(ctx.user))


# ---------------------------------------------------------------------------
# Images
def on_file(ctx: Ctx, data: bytes, filename: str = "upload.jpg") -> None:
    """A photo or PDF arrived. Everything is stored in the receipt inbox, then we ask what it is."""
    if not ctx.user or (not ctx.is_private and ctx.chat_id and not ctx.group):
        return
    today = dt.date.today()
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "jpg").lower()[:5]
    rel = f"uploads/{today:%Y/%m}/{uuid.uuid4().hex}.{ext}"
    path = settings.files_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    up = m.PendingUpload(path=rel, user_id=ctx.user.id, source_group_id=ctx.group_id)
    ctx.db.add(up)
    ctx.db.flush()
    from . import ai
    if ai.enabled() and data:
        if ai.handle_image(ctx, up, data):
            return
    lang = ctx.lang
    choices = [(t("bot_img_receipt", lang), f"img:{up.id}:receipt"), (t("bot_img_slip", lang), f"img:{up.id}:slip"),
               (t("bot_img_tawi", lang), f"img:{up.id}:tawi")]
    if ctx.user.role == m.OWNER and ctx.is_private:
        choices.append((t("bot_img_personal", lang), f"img:{up.id}:personal"))
    choices.append((t("bot_img_ignore", lang), f"img:{up.id}:ignore"))
    ctx.send(line.text(t("bot_image_what", lang), choices))


def _offer_receipt_expense(ctx: Ctx, item: m.ReceiptInbox) -> bool:
    """Read a stored receipt without AI (PDF text or OCR). If we find an amount, offer a one-tap expense."""
    from . import receipt_reader
    info = receipt_reader.read_file(settings.files_dir / item.path, svc.get_company(ctx.db).tax_id or "")
    item.extracted = receipt_reader.to_json(info)
    if not info.get("amount"):
        return False
    msg = t("ai_receipt_seen", ctx.lang, vendor=info.get("vendor") or "-", amount=fmt(D(info["amount"])),
            vat=fmt(D(info.get("vat_amount") or 0)), date=info.get("date") or "-", n=item.id)
    choices = []
    if svc.can(ctx.user, "add_expense"):
        choices.append((t("ai_save_expense_btn", ctx.lang), f"aiexp:{item.id}"))
    choices.append((t("ai_keep_inbox_btn", ctx.lang), f"aiinbox:{item.id}"))
    ctx.send(line.text(msg, choices))
    return True


def _take_recent_upload(ctx: Ctx, kind: str) -> str:
    since = m.now() - dt.timedelta(hours=2)
    up = ctx.db.scalar(select(m.PendingUpload).where(
        m.PendingUpload.user_id == ctx.user.id, m.PendingUpload.resolved.is_(False),
        m.PendingUpload.ai_guess == kind, m.PendingUpload.created_at >= since).order_by(m.PendingUpload.id.desc()))
    if up:
        up.resolved = True
        return up.path
    return ""


def on_action(ctx: Ctx, data: str) -> None:
    if not ctx.user:
        ctx.say("bot_unknown_user")
        return
    from . import ai
    try:
        if ai.on_action(ctx, data):
            return
    except Exception:  # noqa: BLE001
        log.exception("ai action failed")
    parts = data.split(":")
    action = parts[0]
    try:
        if action == "confirm":
            doc = ctx.db.get(m.Document, int(parts[1]))
            if doc and doc.status == "draft":
                _confirm(ctx, doc)
            elif doc:
                ctx.say("bot_issued", doc=t(f"doc_{doc.doc_type}", ctx.lang), number=doc.number or "-")
        elif action == "discard":
            doc = ctx.db.get(m.Document, int(parts[1]))
            if doc and doc.status == "draft":
                svc.delete_draft(ctx.db, ctx.user, doc)
                ctx.say("bot_discarded")
        elif action == "img":
            up = ctx.db.get(m.PendingUpload, int(parts[1]))
            if not up:
                return
            kind = parts[2]
            up.ai_guess = kind
            if kind == "ignore":
                up.resolved = True
                ctx.say("bot_ignored")
            elif kind == "slip":
                invs = svc.open_invoices(ctx.db)
                if not invs:
                    ctx.say("bot_nothing")
                    return
                ctx.send(line.text(t("bot_slip_which", ctx.lang), [
                    (f"{inv.client.name[:10]} {fmt(inv.net_expected, False)}", f"slip:{up.id}:{inv.id}")
                    for inv, _bal in invs[:13]]))
            elif kind == "receipt":
                item = svc.add_to_inbox(ctx.db, ctx.user, up.path, "receipt", source=ctx.source)
                up.resolved = True
                if not _offer_receipt_expense(ctx, item):
                    ctx.say("bot_receipt_stored", n=item.id)
            elif kind == "personal":
                svc.require_owner(ctx.user)
                svc.add_to_inbox(ctx.db, ctx.user, up.path, "receipt", source=ctx.source, personal=True)
                up.resolved = True
                ctx.say("bot_receipt_personal")
            elif kind == "tawi":
                pending = svc.missing_tawi50(ctx.db)
                if not pending:
                    ctx.say("bot_nothing")
                    return
                ctx.send(line.text(t("bot_tawi_which", ctx.lang), [
                    (f"{p.client.name[:12]} {fmt(p.wht_amount, False)}", f"t50:{p.id}:{up.id}") for p in pending[:13]]))
        elif action == "slip":
            up = ctx.db.get(m.PendingUpload, int(parts[1]))
            inv = ctx.db.get(m.Document, int(parts[2]))
            bal = svc.invoice_balance(ctx.db, inv)
            # assume the client paid the remaining balance less the expected withholding
            ratio = bal / inv.total if inv.total else Decimal(1)
            cash = (bal - inv.wht_amount * ratio).quantize(Decimal("0.01"))
            _record_payment(ctx, inv, cash, inv.wht_rate, None, up.path if up else "")
            if up:
                up.resolved = True
        elif action == "t50":
            p = ctx.db.get(m.Payment, int(parts[1]))
            up = ctx.db.get(m.PendingUpload, int(parts[2])) if len(parts) > 2 and parts[2] else None
            if p:
                svc.mark_tawi50(ctx.db, ctx.user, p, path=up.path if up else "", source=ctx.source)
                if up:
                    up.resolved = True
                ctx.say("bot_tawi_marked", client=p.client.name)
        elif action == "lang":
            ctx.user.lang = parts[1]
            ctx.lang = parts[1]
            ctx.say("bot_lang_set")
    except svc.PermissionDenied:
        ctx.say("bot_no_permission")
    except svc.BookError as e:
        _book_error(ctx, e)
