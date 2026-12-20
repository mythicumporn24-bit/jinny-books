"""WhatsApp Cloud API adapter (Meta). 1:1 chats only — WhatsApp Cloud API does not support groups."""
from __future__ import annotations

import hashlib
import hmac
import logging
import os

import httpx

log = logging.getLogger(__name__)
NAME = "whatsapp"
GRAPH = "https://graph.facebook.com/v21.0"
OUTBOX: list[dict] = []


def enabled() -> bool:
    return bool(os.getenv("WHATSAPP_TOKEN") and os.getenv("WHATSAPP_PHONE_NUMBER_ID"))


def _headers() -> dict:
    return {"Authorization": f"Bearer {os.getenv('WHATSAPP_TOKEN', '')}"}


def verify_challenge(mode: str | None, token: str | None, challenge: str | None) -> str | None:
    expected = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
    if mode == "subscribe" and expected and hmac.compare_digest(expected, token or ""):
        return challenge or ""
    return None


def verify_signature(body: bytes, header: str | None, secret: str | None = None) -> bool:
    secret = secret if secret is not None else os.getenv("WHATSAPP_APP_SECRET", "")
    if not secret or not header or not header.startswith("sha256="):
        return False
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, header[7:])


def _interactive(body: str, pairs: list, header: str | None = None) -> dict:
    body = body[:1024] or "-"
    if len(pairs) <= 3:
        inter: dict = {"type": "button", "body": {"text": body}, "action": {"buttons": [
            {"type": "reply", "reply": {"id": d[:256], "title": lbl[:20]}} for lbl, d in pairs]}}
    else:
        inter = {"type": "list", "body": {"text": body}, "action": {"button": "เลือก / Choose", "sections": [
            {"title": "Options", "rows": [{"id": d[:200], "title": lbl[:24]} for lbl, d in pairs[:10]]}]}}
    if header:
        inter["header"] = {"type": "text", "text": header[:60]}
    return {"type": "interactive", "interactive": inter}


def to_whatsapp(msg: dict) -> dict:
    """Neutral message -> WhatsApp message object (without messaging_product / to)."""
    if msg["type"] == "text":
        if msg.get("choices"):
            return _interactive(msg["text"], msg["choices"])
        return {"type": "text", "text": {"body": msg["text"][:4096]}}
    body = "\n".join(msg["lines"])
    if msg.get("link"):
        body += f"\n\n{msg['link'][0]}: {msg['link'][1]}"
    if msg.get("buttons"):
        return _interactive(body, msg["buttons"], header=msg["title"])
    return {"type": "text", "text": {"body": (f"*{msg['title']}*\n" + body)[:4096], "preview_url": False}}


def push(to: str, msgs: list[dict]) -> None:
    if not msgs or not to:
        return
    payloads = [dict(to_whatsapp(m), messaging_product="whatsapp", to=to) for m in msgs]
    if not enabled():
        OUTBOX.append({"kind": "push", "to": to, "messages": payloads})
        return
    url = f"{GRAPH}/{os.getenv('WHATSAPP_PHONE_NUMBER_ID')}/messages"
    for p in payloads:
        r = httpx.post(url, headers=_headers(), json=p, timeout=15)
        if r.status_code >= 300:
            log.warning("WhatsApp send failed %s %s", r.status_code, r.text)


def download_media(media_id: str) -> bytes:
    if not enabled():
        return b""
    r = httpx.get(f"{GRAPH}/{media_id}", headers=_headers(), timeout=15)
    r.raise_for_status()
    f = httpx.get(r.json()["url"], headers=_headers(), timeout=60)
    f.raise_for_status()
    return f.content


def handle_webhook(db, payload: dict) -> None:
    from .. import bot
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for msg in (change.get("value") or {}).get("messages", []) or []:
                try:
                    _handle_message(db, msg, bot)
                    db.commit()
                except Exception:  # noqa: BLE001
                    db.rollback()
                    log.exception("WhatsApp message failed")


def _handle_message(db, msg: dict, bot) -> None:
    wa_id = msg.get("from")
    ctx = bot.Ctx(db, NAME, wa_id, wa_id, True, private_chat_id=wa_id)
    mtype = msg.get("type")
    if mtype == "text":
        bot.on_text(ctx, msg.get("text", {}).get("body", ""), addressed=True)
    elif mtype in ("image", "document"):
        if ctx.user:
            media = msg.get(mtype, {})
            name = media.get("filename") or ("whatsapp.jpg" if mtype == "image" else "whatsapp.pdf")
            bot.on_file(ctx, download_media(media.get("id", "")), name)
    elif mtype == "interactive":
        inter = msg.get("interactive", {})
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        bot.on_action(ctx, reply.get("id", ""))
    elif mtype == "button":  # quick-reply button on a template message
        bot.on_action(ctx, msg.get("button", {}).get("payload", ""))
    push(wa_id, ctx.out)
