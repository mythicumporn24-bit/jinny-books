"""Minimal LINE Messaging API client."""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging

import httpx

from ..config import settings

log = logging.getLogger(__name__)
API = "https://api.line.me/v2/bot"
DATA_API = "https://api-data.line.me/v2/bot"

# When LINE is not configured (tests, local runs) messages are collected here instead.
OUTBOX: list[dict] = []


def verify_signature(body: bytes, signature: str, secret: str | None = None) -> bool:
    secret = secret if secret is not None else settings.line_channel_secret
    if not secret or not signature:
        return False
    digest = hmac.new(secret.encode(), body, hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature)


def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.line_channel_token}", "Content-Type": "application/json"}


def to_line(msg: dict) -> dict:
    """Neutral message (channels.base) -> LINE message object."""
    if msg["type"] == "text":
        m: dict = {"type": "text", "text": msg["text"][:4900]}
        if msg.get("choices"):
            m["quickReply"] = {"items": [
                {"type": "action", "action": {"type": "postback", "label": lbl[:20], "data": data, "displayText": lbl}}
                for lbl, data in msg["choices"][:13]]}
        return m
    body = [{"type": "text", "text": msg["title"], "weight": "bold", "size": "md", "wrap": True}]
    body += [{"type": "text", "text": ln or " ", "size": "sm", "wrap": True, "color": "#444444"} for ln in msg["lines"]]
    footer = []
    for i, (label, data) in enumerate(msg.get("buttons") or []):
        footer.append({"type": "button", "style": "primary" if i == 0 else "secondary", "height": "sm",
                       "action": {"type": "postback", "label": label[:40], "data": data, "displayText": label}})
    if msg.get("link"):
        footer.append({"type": "button", "style": "link", "height": "sm",
                       "action": {"type": "uri", "label": msg["link"][0][:40], "uri": msg["link"][1]}})
    bubble: dict = {"type": "bubble", "body": {"type": "box", "layout": "vertical", "spacing": "sm", "contents": body}}
    if footer:
        bubble["footer"] = {"type": "box", "layout": "vertical", "spacing": "sm", "contents": footer}
    return {"type": "flex", "altText": msg["title"][:400], "contents": bubble}


NAME = "line"


def enabled() -> bool:
    return settings.line_enabled


def reply(reply_token: str, messages: list[dict]) -> None:
    if not messages:
        return
    messages = [to_line(x) for x in messages]
    if not settings.line_enabled or not reply_token:
        OUTBOX.append({"kind": "reply", "token": reply_token, "messages": messages})
        return
    for i in range(0, len(messages), 5):
        r = httpx.post(f"{API}/message/reply", headers=_headers(), timeout=15,
                       json={"replyToken": reply_token, "messages": messages[i:i + 5]})
        if r.status_code >= 300:
            log.warning("LINE reply failed %s %s", r.status_code, r.text)
        break  # a reply token can only be used once (max 5 messages)


def push(to: str, messages: list[dict]) -> None:
    if not messages or not to:
        return
    messages = [to_line(x) for x in messages]
    if not settings.line_enabled:
        OUTBOX.append({"kind": "push", "to": to, "messages": messages})
        return
    for i in range(0, len(messages), 5):
        r = httpx.post(f"{API}/message/push", headers=_headers(), timeout=15,
                       json={"to": to, "messages": messages[i:i + 5]})
        if r.status_code >= 300:
            log.warning("LINE push failed %s %s", r.status_code, r.text)


def get_content(message_id: str) -> bytes:
    if not settings.line_enabled:
        return b""
    r = httpx.get(f"{DATA_API}/message/{message_id}/content", headers=_headers(), timeout=30)
    r.raise_for_status()
    return r.content


def leave_group(group_id: str) -> None:
    if not settings.line_enabled:
        OUTBOX.append({"kind": "leave", "to": group_id})
        return
    httpx.post(f"{API}/group/{group_id}/leave", headers=_headers(), timeout=15)


def quota_used() -> dict:
    if not settings.line_enabled:
        return {}
    try:
        q = httpx.get(f"{API}/message/quota", headers=_headers(), timeout=10).json()
        u = httpx.get(f"{API}/message/quota/consumption", headers=_headers(), timeout=10).json()
        return {"quota": q.get("value"), "used": u.get("totalUsage")}
    except Exception:  # noqa: BLE001
        return {}


# ---------------------------------------------------------------------------
def handle_webhook(db, payload: dict) -> None:
    from .. import bot
    for event in payload.get("events", []):
        try:
            _handle_event(db, event, bot)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
            log.exception("LINE event failed")


def _handle_event(db, event: dict, bot) -> None:
    src = event.get("source", {})
    is_private = src.get("type") == "user"
    chat_id = src.get("groupId") or src.get("roomId") or src.get("userId")
    ctx = bot.Ctx(db, NAME, src.get("userId"), chat_id, is_private,
                  private_chat_id=src.get("userId") if is_private else None)
    etype = event.get("type")
    if etype == "join":
        bot.on_join(ctx)
    elif etype == "follow":
        bot.on_follow(ctx)
    elif etype == "message":
        msg = event.get("message", {})
        if msg.get("type") == "text":
            text = msg.get("text", "")
            addressed = False
            for mt in (msg.get("mention") or {}).get("mentionees", []):
                if mt.get("isSelf"):
                    start, length = mt.get("index", 0), mt.get("length", 0)
                    text = (text[:start] + text[start + length:]).strip()
                    addressed = True
            bot.on_text(ctx, text, addressed=addressed)
        elif msg.get("type") in ("image", "file"):
            if ctx.user:
                name = msg.get("fileName") or "line.jpg"
                bot.on_file(ctx, get_content(msg.get("id", "")), name)
    elif etype == "postback":
        bot.on_action(ctx, event.get("postback", {}).get("data", ""))
    reply(event.get("replyToken", ""), ctx.out)
