"""Email adapter: send via SMTP, receive by polling an IMAP inbox (call poll_inbox from the scheduler)."""
from __future__ import annotations

import email as _email
import email.utils
import html
import imaplib
import logging
import os
import smtplib
from email.header import decode_header, make_header
from email.message import EmailMessage

from .base import as_plain

log = logging.getLogger(__name__)
NAME = "email"
OUTBOX: list[dict] = []


def enabled() -> bool:
    return bool(os.getenv("SMTP_HOST"))


def inbox_enabled() -> bool:
    return bool(os.getenv("IMAP_HOST") and os.getenv("IMAP_USER"))


def render(msgs: list[dict]) -> tuple[str, str]:
    plain = "\n\n".join(as_plain(m) for m in msgs)
    parts = []
    for m in msgs:
        if m["type"] == "text":
            body = "<p>" + html.escape(m["text"]).replace("\n", "<br>") + "</p>"
            if m.get("choices"):
                body += "<ol>" + "".join(f"<li>{html.escape(lbl)}</li>" for lbl, _ in m["choices"]) + "</ol>"
        else:
            body = (f"<div style='border:1px solid #ddd;border-radius:8px;padding:12px;margin:8px 0'>"
                    f"<h3 style='margin:0 0 6px'>{html.escape(m['title'])}</h3>"
                    + "<br>".join(html.escape(x) for x in m["lines"]))
            if m.get("link"):
                body += f"<p><a href='{html.escape(m['link'][1])}'>{html.escape(m['link'][0])}</a></p>"
            body += "</div>"
        parts.append(body)
    doc = ("<html><body style='font-family:Sarabun,Helvetica,Arial,sans-serif;color:#222'>"
           + "".join(parts) + "<p style='color:#888;font-size:12px'>— Jinny / จินนี่</p></body></html>")
    return plain, doc


def push(address: str, msgs: list[dict], subject: str | None = None) -> None:
    if not msgs or not address:
        return
    plain, doc = render(msgs)
    subject = subject or (msgs[0].get("title") if msgs[0]["type"] == "card" else None) or "จินนี่ / Jinny"
    if not enabled():
        OUTBOX.append({"kind": "push", "to": address, "subject": subject, "text": plain, "html": doc})
        return
    em = EmailMessage()
    em["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER", "")
    em["To"] = address
    em["Subject"] = subject
    em.set_content(plain)
    em.add_alternative(doc, subtype="html")
    port = int(os.getenv("SMTP_PORT", "587"))
    cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    with cls(os.getenv("SMTP_HOST"), port, timeout=30) as s:
        if port != 465:
            s.starttls()
        if os.getenv("SMTP_USER"):
            s.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
        s.send_message(em)


def _dec(v: str | None) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:  # noqa: BLE001
        return v or ""


def parse_message(raw: bytes) -> dict:
    """-> {sender, subject, first_line, files: [(name, bytes)]}"""
    msg = _email.message_from_bytes(raw)
    sender = email.utils.parseaddr(msg.get("From", ""))[1].lower()
    subject = _dec(msg.get("Subject"))
    body, files = "", []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        fname = part.get_filename()
        if fname or ctype.startswith("image/") or ctype == "application/pdf":
            if ctype.startswith("image/") or ctype == "application/pdf" or (fname or "").lower().endswith(".pdf"):
                ext = "pdf" if ctype == "application/pdf" else (ctype.split("/")[-1] if ctype.startswith("image/") else "bin")
                files.append((_dec(fname) or f"email.{ext}", part.get_payload(decode=True) or b""))
        elif ctype == "text/plain" and not body:
            body = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "replace")
    first = next((ln.strip() for ln in body.splitlines() if ln.strip() and not ln.startswith(">")), "")
    return {"sender": sender, "subject": subject, "first_line": first, "files": files}


def _strip_re(s: str) -> str:
    while s.lower().startswith(("re:", "fw:", "fwd:")):
        s = s.split(":", 1)[1].strip()
    return s


def handle_email(db, parsed: dict) -> bool:
    """Feed one parsed email to the bot. Returns False if the sender is unknown."""
    from sqlalchemy import func, select

    from .. import bot
    from .. import models as m
    addr = parsed["sender"]
    user = db.scalar(select(m.User).where(func.lower(m.User.email) == addr)) if addr else None
    if not user:
        return False
    if not db.scalar(select(m.Identity).where(m.Identity.channel == NAME, m.Identity.external_id == addr)):
        db.add(m.Identity(user_id=user.id, channel=NAME, external_id=addr, private_chat_id=addr))
        db.flush()
    try:
        ctx = bot.Ctx(db, NAME, addr, addr, True, private_chat_id=addr)
        for name, data in parsed["files"]:
            bot.on_file(ctx, data, name)
        text = " ".join(x for x in (_strip_re(parsed["subject"]), parsed["first_line"]) if x).strip()
        if text and not parsed["files"]:
            bot.on_text(ctx, text, addressed=True)
        elif text and parsed["files"]:
            # subject usually describes the attachment ("invoice ABC"); only run it if it is a command
            head = text.split(" ")[0].lower().lstrip("/")
            if head in getattr(bot, "ALIASES", {}):
                bot.on_text(ctx, text, addressed=True)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("email handling failed")
        return True
    push(addr, ctx.out, subject="Re: " + (parsed["subject"] or "Jinny"))
    return True


def poll_inbox(db) -> int:
    """Read unseen mail from IMAP and hand it to the bot. Returns the number of messages processed."""
    if not inbox_enabled():
        return 0
    n = 0
    imap = imaplib.IMAP4_SSL(os.getenv("IMAP_HOST"), int(os.getenv("IMAP_PORT", "993")))
    try:
        imap.login(os.getenv("IMAP_USER"), os.getenv("IMAP_PASSWORD", ""))
        imap.select("INBOX")
        _typ, data = imap.search(None, "UNSEEN")
        for num in (data[0] or b"").split():
            _typ, msgdata = imap.fetch(num, "(RFC822)")
            raw = next((x[1] for x in msgdata if isinstance(x, tuple)), b"")
            if not raw:
                continue
            try:
                if handle_email(db, parse_message(raw)):
                    n += 1
            except Exception:  # noqa: BLE001
                log.exception("email %s failed", num)
            imap.store(num, "+FLAGS", "\\Seen")
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass
    return n
