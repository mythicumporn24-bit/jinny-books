"""Telegram Bot API adapter (webhook mode)."""
from __future__ import annotations

import hmac
import logging
import os

import httpx

log = logging.getLogger(__name__)
NAME = "telegram"
OUTBOX: list[dict] = []


def _token() -> str:
    return os.getenv("TELEGRAM_BOT_TOKEN", "")


def _api(method: str) -> str:
    return f"https://api.telegram.org/bot{_token()}/{method}"


def enabled() -> bool:
    return bool(_token())


def verify_secret(header_value: str | None, secret: str | None = None) -> bool:
    secret = secret if secret is not None else os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    if not secret:
        return False
    return hmac.compare_digest(secret, header_value or "")


_LONG: dict[str, str] = {}  # callback_data is limited to 64 bytes; longer actions are kept here by hash


def _cb(data: str) -> str:
    if len(data.encode()) <= 64:
        return data
    import hashlib
    key = "~" + hashlib.sha1(data.encode()).hexdigest()[:20]
    _LONG[key] = data
    return key


def _uncb(data: str) -> str:
    return _LONG.get(data, data)


def to_telegram(msg: dict) -> dict:
    """Neutral message -> sendMessage params (without chat_id)."""
    rows: list[list[dict]] = []
    if msg["type"] == "text":
        text = msg["text"]
        rows = [[{"text": lbl[:60], "callback_data": _cb(d)}] for lbl, d in msg.get("choices") or []]
    else:
        text = "<b>" + _esc(msg["title"]) + "</b>\n" + "\n".join(_esc(x) for x in msg["lines"])
        rows = [[{"text": lbl[:60], "callback_data": _cb(d)}] for lbl, d in msg.get("buttons") or []]
        if msg.get("link"):
            rows.append([{"text": msg["link"][0][:60], "url": msg["link"][1]}])
    out: dict = {"text": text[:4096]}
    if msg["type"] == "card":
        out["parse_mode"] = "HTML"
    if rows:
        out["reply_markup"] = {"inline_keyboard": rows}
    return out


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def push(chat_id: str, msgs: list[dict]) -> None:
    if not msgs or not chat_id:
        return
    payloads = [dict(to_telegram(m), chat_id=chat_id) for m in msgs]
    if not enabled():
        OUTBOX.append({"kind": "push", "to": chat_id, "messages": payloads})
        return
    for p in payloads:
        r = httpx.post(_api("sendMessage"), json=p, timeout=15)
        if r.status_code >= 300:
            log.warning("Telegram send failed %s %s", r.status_code, r.text)


def download_file(file_id: str) -> bytes:
    if not enabled():
        return b""
    r = httpx.get(_api("getFile"), params={"file_id": file_id}, timeout=15)
    r.raise_for_status()
    path = r.json()["result"]["file_path"]
    f = httpx.get(f"https://api.telegram.org/file/bot{_token()}/{path}", timeout=60)
    f.raise_for_status()
    return f.content


def answer_callback(cb_id: str) -> None:
    if not enabled():
        OUTBOX.append({"kind": "answer_callback", "id": cb_id})
        return
    httpx.post(_api("answerCallbackQuery"), json={"callback_query_id": cb_id}, timeout=10)


def _addressed(text: str, is_private: bool) -> tuple[str, bool]:
    uname = os.getenv("TELEGRAM_BOT_USERNAME", "").lstrip("@")
    if uname and f"@{uname}".lower() in text.lower():
        i = text.lower().index(f"@{uname}".lower())
        text = (text[:i] + text[i + len(uname) + 1:]).strip()
        return text, True
    if is_private or text.startswith("/"):
        return text, True
    return text, False


def handle_update(db, update: dict) -> None:
    from .. import bot
    try:
        _handle(db, update, bot)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("Telegram update failed")


def _ctx(bot, db, user: dict, chat: dict):
    is_private = chat.get("type") == "private"
    uid = str(user.get("id")) if user.get("id") is not None else None
    return bot.Ctx(db, NAME, uid, str(chat.get("id")), is_private,
                   private_chat_id=str(chat.get("id")) if is_private else None)


def _handle(db, update: dict, bot) -> None:
    if "callback_query" in update:
        cq = update["callback_query"]
        chat = (cq.get("message") or {}).get("chat") or {"id": cq["from"]["id"], "type": "private"}
        ctx = _ctx(bot, db, cq.get("from", {}), chat)
        bot.on_action(ctx, _uncb(cq.get("data", "")))
        answer_callback(cq.get("id", ""))
        push(ctx.chat_id, ctx.out)
        return
    if "my_chat_member" in update:
        mcm = update["my_chat_member"]
        if mcm.get("new_chat_member", {}).get("status") in ("member", "administrator") and \
                mcm.get("chat", {}).get("type") != "private":
            ctx = _ctx(bot, db, mcm.get("from", {}), mcm["chat"])
            bot.on_join(ctx)
            push(ctx.chat_id, ctx.out)
        return
    msg = update.get("message") or update.get("edited_message")
    if not msg:
        return
    chat = msg.get("chat", {})
    if chat.get("type") not in ("private", "group", "supergroup"):
        return
    ctx = _ctx(bot, db, msg.get("from", {}), chat)
    if "text" in msg:
        text, addressed = _addressed(msg["text"], ctx.is_private)
        if text.strip().lower() == "/start" and ctx.is_private and not ctx.user:
            bot.on_follow(ctx)
        else:
            bot.on_text(ctx, text, addressed=addressed)
    elif ctx.user and ("photo" in msg or "document" in msg):
        if "photo" in msg:
            fid, name = msg["photo"][-1]["file_id"], "telegram.jpg"
        else:
            fid, name = msg["document"]["file_id"], msg["document"].get("file_name") or "telegram.pdf"
        bot.on_file(ctx, download_file(fid), name)
        if msg.get("caption"):
            text, addressed = _addressed(msg["caption"], ctx.is_private)
            if addressed:
                bot.on_text(ctx, text, addressed=True)
    push(ctx.chat_id, ctx.out)
