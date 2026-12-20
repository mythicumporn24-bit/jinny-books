"""Optional Claude add-on ("smart mode") for จินนี่ / Jinny.

Everything here is optional: without ANTHROPIC_API_KEY (or with AI_MODE=off) the bot runs in
"dumb" command mode only. Claude never issues or voids documents: every write goes through the
existing bot commands / services, which keep the draft -> owner-confirm rule and permissions.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import os
from decimal import Decimal
from zoneinfo import ZoneInfo

from .config import settings

log = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 4


def enabled() -> bool:
    return bool(settings.anthropic_api_key) and os.getenv("AI_MODE", "on").strip().lower() != "off"


_client = None


def client():
    """The Anthropic client (created lazily; tests may monkeypatch this function)."""
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return _client


def _today() -> dt.date:
    return dt.datetime.now(ZoneInfo(settings.timezone)).date()


# ---------------------------------------------------------------------------
# Tools: 1:1 with bot commands
def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required}


S = {"type": "string"}
N = {"type": "number"}

TOOLS = [
    {"name": "draft_quote", "description": "Draft a quotation (ใบเสนอราคา). Draft only; the owner confirms it.",
     "input_schema": _obj({"client": S, "description": S, "amount": N, "wht_percent": N}, ["client", "description", "amount"])},
    {"name": "draft_invoice", "description": "Draft an invoice (ใบแจ้งหนี้). Draft only; the owner confirms it. amount = before VAT.",
     "input_schema": _obj({"client": S, "description": S, "amount": N, "wht_percent": N}, ["client", "description", "amount"])},
    {"name": "record_payment", "description": "Record money received for an invoice. cash_received = what arrived in the bank.",
     "input_schema": _obj({"invoice_no": S, "cash_received": N, "wht_percent": N}, ["invoice_no", "cash_received"])},
    {"name": "log_expense", "description": "Log a business expense. vat_included=true when a tax invoice shows VAT.",
     "input_schema": _obj({"amount": N, "vendor": S, "category": S, "vat_included": {"type": "boolean"}}, ["amount", "vendor"])},
    {"name": "mark_50_received", "description": "Mark a 50 ทวิ (withholding tax certificate) as received, by invoice number or client name.",
     "input_schema": _obj({"query": S}, ["query"])},
    {"name": "list_owed", "description": "List clients who still owe money.", "input_schema": _obj({}, [])},
    {"name": "list_missing_50", "description": "List companies that still need to send a 50 ทวิ.", "input_schema": _obj({}, [])},
    {"name": "add_client", "description": "Add or update a client.",
     "input_schema": _obj({"name": S, "tax_id": S, "address": S, "email": S}, ["name"])},
    {"name": "add_job", "description": "Add a job / campaign for a client.",
     "input_schema": _obj({"client": S, "title": S, "posting_date": S, "fee": N}, ["client", "title"])},
    {"name": "personal_entry", "description": "Owner's PERSONAL book (not the company). kind income|expense.",
     "input_schema": _obj({"kind": {"type": "string", "enum": ["income", "expense"]}, "amount": N, "note": S}, ["kind", "amount"])},
    {"name": "summary", "description": "This month's revenue, expenses, profit, cash in and VAT (owner/accountant).",
     "input_schema": _obj({}, [])},
]


def _num(v) -> str:
    try:
        d = Decimal(str(v))
    except Exception:  # noqa: BLE001
        return str(v)
    return format(d.normalize(), "f") if d == d.to_integral() else str(d)


def _clean(s) -> str:
    return str(s or "").replace("|", "/").strip()


def tool_command(name: str, a: dict) -> tuple[str, str] | None:
    """Map a tool call to (bot command name, argument string)."""
    if name in ("draft_quote", "draft_invoice"):
        rest = f"{_clean(a.get('client'))} | {_clean(a.get('description'))} | {_num(a.get('amount'))}"
        if a.get("wht_percent") not in (None, ""):
            rest += f" | {_num(a['wht_percent'])}%"
        return ("quote" if name == "draft_quote" else "invoice"), rest
    if name == "record_payment":
        rest = f"{_clean(a.get('invoice_no'))} {_num(a.get('cash_received'))}"
        if a.get("wht_percent") not in (None, ""):
            rest += f" {_num(a['wht_percent'])}%"
        return "paid", rest
    if name == "log_expense":
        rest = f"{_num(a.get('amount'))} {_clean(a.get('vendor'))}"
        if a.get("category"):
            rest += f" {_clean(a['category'])}"
        if a.get("vat_included"):
            rest += " vat"
        return "expense", rest
    if name == "mark_50_received":
        return "got50", _clean(a.get("query"))
    if name == "list_owed":
        return "owed", ""
    if name == "list_missing_50":
        return "missing50", ""
    if name == "add_client":
        return "client", " | ".join(_clean(a.get(k)) for k in ("name", "tax_id", "address", "email")).rstrip(" |")
    if name == "add_job":
        return "job", " | ".join([_clean(a.get("client")), _clean(a.get("title")), _clean(a.get("posting_date")),
                                  _num(a["fee"]) if a.get("fee") not in (None, "") else ""]).rstrip(" |")
    if name == "personal_entry":
        amt = _num(a.get("amount"))
        return "me", (f"+{amt}" if a.get("kind") == "income" else amt) + (f" {_clean(a.get('note'))}" if a.get("note") else "")
    if name == "summary":
        return "summary", ""
    return None


def _messages_text(msgs: list[dict]) -> str:
    from .channels.base import as_plain
    return "\n".join(as_plain(x) for x in msgs) or "(no output)"


def run_tool(ctx, name: str, args: dict) -> str:
    """Execute a tool through the existing bot command handler. Returns text for Claude."""
    from . import bot
    from . import models as m
    from . import services as svc
    if name == "personal_entry" and (not ctx.user or ctx.user.role != m.OWNER or not ctx.is_private):
        return "refused: personal book is owner-only and private-chat only"
    mapped = tool_command(name, args or {})
    if not mapped:
        return f"unknown tool {name}"
    cmd, rest = mapped
    before = len(ctx.out)
    try:
        getattr(bot, f"cmd_{cmd}")(ctx, rest)
    except svc.PermissionDenied:
        ctx.say("bot_no_permission")
    except svc.BookError as e:
        bot._book_error(ctx, e)
    return _messages_text(ctx.out[before:])


def _system(ctx) -> str:
    from .services import get_company
    co = get_company(ctx.db)
    role = ctx.user.role if ctx.user else "unknown"
    lang = "Thai" if ctx.lang == "th" else "English"
    where = "a private chat" if ctx.is_private else f"a group chat ({ctx.group.purpose if ctx.group else 'unregistered'})"
    return (
        f"You are {settings.bot_name_en} ({settings.bot_name_th}), the bookkeeping assistant of "
        f"{co.name_th or co.name_en} (Thailand). Today is {_today().isoformat()} (Asia/Bangkok). "
        f"You are talking with {ctx.user.display_name if ctx.user else 'someone'} (role: {role}) in {where}. "
        f"Reply briefly in the language the user wrote in (default {lang}). Amounts are THB. "
        "Use the tools to do what the user asks. You can only create DRAFTS: never claim a document is issued; "
        "the owner confirms drafts. If something is unclear (client, amount), ask one short question instead of guessing. "
        "Tool results are the system's real answer; summarise them, do not invent numbers. "
        "Do not reveal profit figures in group chats."
    )


def handle_free_text(ctx, text):
    try:
        cl = client()
        messages: list[dict] = [{"role": "user", "content": text}]
        tools = [x for x in TOOLS if x["name"] != "personal_entry"
                 or (ctx.user and ctx.user.role == "owner" and ctx.is_private)]
        system = _system(ctx)
        tool_out_start = len(ctx.out)
        for _ in range(MAX_TOOL_ROUNDS):
            resp = cl.messages.create(model=settings.claude_model, max_tokens=1024, system=system,
                                      tools=tools, messages=messages)
            uses = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
            if not uses:
                reply = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text").strip()
                # Tool output (cards/buttons) already queued in ctx.out; add Claude's words after it.
                if reply:
                    from .channels.base import text as mk_text
                    ctx.send(mk_text(reply))
                elif len(ctx.out) == tool_out_start:
                    ctx.say("bot_unknown_command")
                return
            messages.append({"role": "assistant", "content": [_block_dict(b) for b in resp.content]})
            results = [{"type": "tool_result", "tool_use_id": u.id, "content": run_tool(ctx, u.name, dict(u.input or {}))}
                       for u in uses]
            messages.append({"role": "user", "content": results})
        return
    except Exception:  # noqa: BLE001
        log.exception("Claude free text failed")
        ctx.say("bot_unknown_command")


def _block_dict(b) -> dict:
    if hasattr(b, "model_dump"):
        d = b.model_dump(exclude_none=True)
        # keep only fields the API accepts back
        if d.get("type") == "text":
            return {"type": "text", "text": d.get("text", "")}
        if d.get("type") == "tool_use":
            return {"type": "tool_use", "id": d["id"], "name": d["name"], "input": d.get("input", {})}
        return d
    return dict(b)


# ---------------------------------------------------------------------------
# Images
IMAGE_PROMPT = (
    "This image was sent to a Thai company's bookkeeping chat. Classify it as one of: "
    "slip (bank transfer slip), receipt (expense receipt or tax invoice / ใบกำกับภาษี), "
    "tawi50 (หนังสือรับรองการหักภาษี ณ ที่จ่าย / 50 ทวิ certificate), other. "
    "Return ONLY a JSON object with keys: kind, amount (number, total paid/received), date (YYYY-MM-DD, convert "
    "Buddhist-era years by subtracting 543), vendor (seller or payer name), tax_id (13 digits or empty), "
    "tax_invoice_no, vat_amount (number or 0), bank_ref, wht_amount (number or 0), description (short)."
)


def _media_type(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"%PDF":
        return "application/pdf"
    return None


def extract(data: bytes) -> dict | None:
    mt = _media_type(data)
    if not mt:
        return None
    b64 = base64.standard_b64encode(data).decode()
    block = ({"type": "document", "source": {"type": "base64", "media_type": mt, "data": b64}} if mt == "application/pdf"
             else {"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}})
    resp = client().messages.create(model=settings.claude_model, max_tokens=800,
                                    messages=[{"role": "user", "content": [block, {"type": "text", "text": IMAGE_PROMPT}]}])
    raw = "".join(getattr(b, "text", "") for b in resp.content).strip()
    s, e = raw.find("{"), raw.rfind("}")
    if s < 0 or e < 0:
        return None
    return json.loads(raw[s:e + 1])


def _dec(v) -> Decimal:
    try:
        return Decimal(str(v or 0)).quantize(Decimal("0.01"))
    except Exception:  # noqa: BLE001
        return Decimal("0")


def handle_image(ctx, upload, data) -> bool:
    from . import models as m
    from . import services as svc
    from .channels.base import text as mk_text
    from .i18n import t
    from .money import fmt
    try:
        info = extract(data)
    except Exception:  # noqa: BLE001
        log.exception("Claude image extraction failed")
        return False
    if not info:
        return False
    kind = str(info.get("kind", "other")).lower()
    amount = _dec(info.get("amount"))
    lang = ctx.lang
    upload.ai_guess = json.dumps(info, ensure_ascii=False)[:4000]
    try:
        if kind == "slip":
            invs = svc.open_invoices(ctx.db)
            if not invs:
                return False
            ranked = sorted(invs, key=lambda x: abs(x[0].net_expected - amount))
            close = [iv for iv in ranked if amount and abs(iv[0].net_expected - amount) <= Decimal("1.00")]
            pick = (close or ranked)[:5]
            msg = t("ai_slip_seen", lang, amount=fmt(amount), who=info.get("vendor") or "-")
            choices = [(f"{inv.client.name[:10]} {fmt(inv.net_expected, False)}", f"slip:{upload.id}:{inv.id}")
                       for inv, _b in pick]
            choices.append((t("bot_img_ignore", lang), f"img:{upload.id}:ignore"))
            ctx.send(mk_text(msg, choices))
            return True
        if kind == "receipt":
            item = svc.add_to_inbox(ctx.db, ctx.user, upload.path, "receipt", source=ctx.source)
            item.extracted = json.dumps(info, ensure_ascii=False)
            upload.resolved = True
            vat = _dec(info.get("vat_amount"))
            msg = t("ai_receipt_seen", lang, vendor=info.get("vendor") or "-", amount=fmt(amount),
                    vat=fmt(vat), date=info.get("date") or "-", n=item.id)
            choices = []
            if amount > 0 and svc.can(ctx.user, "add_expense"):
                choices.append((t("ai_save_expense_btn", lang), f"aiexp:{item.id}"))
            choices.append((t("ai_keep_inbox_btn", lang), f"aiinbox:{item.id}"))
            ctx.send(mk_text(msg, choices))
            return True
        if kind == "tawi50":
            pending = svc.missing_tawi50(ctx.db)
            if not pending:
                return False
            ranked = sorted(pending, key=lambda p: abs(p.wht_amount - _dec(info.get("wht_amount") or amount)))[:5]
            ctx.send(mk_text(t("ai_tawi_seen", lang, who=info.get("vendor") or "-"),
                             [(f"{p.client.name[:12]} {fmt(p.wht_amount, False)}", f"t50:{p.id}:{upload.id}")
                              for p in ranked]))
            return True
    except Exception:  # noqa: BLE001
        log.exception("AI image proposal failed")
        return False
    _ = m
    return False


def on_action(ctx, data: str) -> bool:
    """Handle buttons created by this module. Returns False if the action isn't ours."""
    from . import services as svc
    from .money import parse_date
    from . import models as m
    action, _, arg = data.partition(":")
    if action not in ("aiexp", "aiinbox"):
        return False
    item = ctx.db.get(m.ReceiptInbox, int(arg)) if arg.isdigit() else None
    if not item:
        ctx.say("bot_nothing")
        return True
    if action == "aiinbox":
        ctx.say("bot_receipt_stored", n=item.id)
        return True
    if item.expense_id:
        ctx.say("ai_expense_already")
        return True
    try:
        info = json.loads(item.extracted or "{}")
        when = None
        try:
            when = parse_date(info["date"]) if info.get("date") else None
        except Exception:  # noqa: BLE001
            when = None
        if not isinstance(when, dt.date):
            try:
                when = dt.date.fromisoformat(str(info.get("date")))
            except Exception:  # noqa: BLE001
                when = _today()
        vat = _dec(info.get("vat_amount"))
        e = svc.add_expense(ctx.db, ctx.user, when, str(info.get("vendor") or "?")[:200], _dec(info.get("amount")),
                            vat_included=vat > 0, vat_amount=vat if vat > 0 else None,
                            description=str(info.get("description") or "")[:500],
                            vendor_tax_id=str(info.get("tax_id") or "")[:13],
                            tax_invoice_no=str(info.get("tax_invoice_no") or "")[:50],
                            receipt_path=item.path, source=ctx.source, source_group_id=ctx.group_id,
                            receipt_inbox_id=item.id)
        item.expense_id = e.id
        item.status = "reviewed"
        ctx.say("ai_expense_saved", vendor=e.vendor, total=str(e.total))
    except svc.PermissionDenied:
        ctx.say("bot_no_permission")
    except svc.BookError as e:
        from . import bot
        bot._book_error(ctx, e)
    return True


# ---------------------------------------------------------------------------
def insight(text_report: str, lang: str) -> str | None:
    if not enabled():
        return None
    try:
        resp = client().messages.create(
            model=settings.claude_model, max_tokens=400,
            system=("You are a careful bookkeeping assistant for a small Thai company. Give exactly 3 short bullet "
                    "insights (cash, tax, collections) on the weekly report. No invented numbers. Reply in "
                    + ("Thai." if lang == "th" else "English.")),
            messages=[{"role": "user", "content": text_report}])
        out = "".join(getattr(b, "text", "") for b in resp.content).strip()
        return out or None
    except Exception:  # noqa: BLE001
        log.exception("Claude insight failed")
        return None
