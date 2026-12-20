"""Discord adapter using the HTTP Interactions endpoint (no gateway connection needed).

Users talk to the bot with the slash command /jinny text:<...> [file:<attachment>] and by pressing buttons.
Register the command once:  python -m app.channels.discord register
"""
from __future__ import annotations

import logging
import os
import sys

import httpx

log = logging.getLogger(__name__)
NAME = "discord"
API = "https://discord.com/api/v10"
OUTBOX: list[dict] = []
COMMAND = "jinny"


def enabled() -> bool:
    return bool(os.getenv("DISCORD_BOT_TOKEN"))


def _headers() -> dict:
    return {"Authorization": f"Bot {os.getenv('DISCORD_BOT_TOKEN', '')}", "Content-Type": "application/json"}


def verify_signature(body: bytes, signature: str | None, timestamp: str | None, public_key: str | None = None) -> bool:
    public_key = public_key if public_key is not None else os.getenv("DISCORD_PUBLIC_KEY", "")
    if not public_key or not signature or not timestamp:
        return False
    try:
        from nacl.exceptions import BadSignatureError
        from nacl.signing import VerifyKey
        VerifyKey(bytes.fromhex(public_key)).verify(timestamp.encode() + body, bytes.fromhex(signature))
        return True
    except (BadSignatureError, ValueError, ImportError):
        return False
    except Exception:  # noqa: BLE001
        return False


def _buttons(pairs, link=None) -> list[dict]:
    btns = [{"type": 2, "style": 1 if i == 0 else 2, "label": lbl[:80], "custom_id": d[:100]}
            for i, (lbl, d) in enumerate(pairs)]
    if link:
        btns.append({"type": 2, "style": 5, "label": link[0][:80], "url": link[1]})
    btns = btns[:25]
    return [{"type": 1, "components": btns[i:i + 5]} for i in range(0, len(btns), 5)]


def to_discord(msgs: list[dict]) -> dict:
    """Neutral messages -> one Discord message payload {content, embeds, components}."""
    content: list[str] = []
    embeds: list[dict] = []
    pairs: list = []
    link = None
    for m in msgs:
        if m["type"] == "text":
            content.append(m["text"])
            pairs += m.get("choices") or []
        else:
            embeds.append({"title": m["title"][:256], "description": "\n".join(m["lines"])[:4000] or "-",
                           "color": 0x2E7D6B})
            pairs += m.get("buttons") or []
            if m.get("link"):
                link = m["link"]
                embeds[-1]["url"] = m["link"][1]
    out: dict = {"content": "\n\n".join(content)[:2000]}
    if embeds:
        out["embeds"] = embeds[:10]
    comps = _buttons(pairs, link)
    if comps:
        out["components"] = comps
    return out


def _dm_channel(user_id: str) -> str:
    r = httpx.post(f"{API}/users/@me/channels", headers=_headers(), json={"recipient_id": user_id}, timeout=15)
    r.raise_for_status()
    return r.json()["id"]


def push(chat_id: str, msgs: list[dict]) -> None:
    """chat_id is a channel id, or "user:<id>" for a direct message (resolved at push time)."""
    if not msgs or not chat_id:
        return
    payload = to_discord(msgs)
    if not enabled():
        OUTBOX.append({"kind": "push", "to": chat_id, "message": payload})
        return
    channel = _dm_channel(chat_id[5:]) if chat_id.startswith("user:") else chat_id
    r = httpx.post(f"{API}/channels/{channel}/messages", headers=_headers(), json=payload, timeout=15)
    if r.status_code >= 300:
        log.warning("Discord send failed %s %s", r.status_code, r.text)


def _download(url: str) -> bytes:
    if not url.startswith("https://"):
        return b""
    r = httpx.get(url, timeout=60)
    r.raise_for_status()
    return r.content


def handle_interaction(db, payload: dict) -> dict:
    """Return the interaction response JSON."""
    itype = payload.get("type")
    if itype == 1:
        return {"type": 1}
    from .. import bot
    member = payload.get("member") or {}
    user = member.get("user") or payload.get("user") or {}
    uid = str(user.get("id", "")) or None
    in_guild = bool(payload.get("guild_id"))
    chat_id = str(payload.get("channel_id", "")) if in_guild else f"user:{uid}"
    try:
        ctx = bot.Ctx(db, NAME, uid, chat_id, not in_guild, private_chat_id=None if in_guild else f"user:{uid}")
        data = payload.get("data") or {}
        if itype == 2:
            opts = {o.get("name"): o.get("value") for o in data.get("options") or []}
            if opts.get("file"):
                att = ((data.get("resolved") or {}).get("attachments") or {}).get(str(opts["file"])) or {}
                if ctx.user and att.get("url"):
                    bot.on_file(ctx, _download(att["url"]), att.get("filename") or "discord.jpg")
            text = str(opts.get("text") or "").strip()
            if text or not opts.get("file"):
                bot.on_text(ctx, text or "help", addressed=True)
        elif itype == 3:
            bot.on_action(ctx, data.get("custom_id", ""))
        db.commit()
        out = ctx.out
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("Discord interaction failed")
        out = [{"type": "text", "text": "ขออภัย เกิดข้อผิดพลาด / Sorry, something went wrong.", "choices": []}]
    msg = to_discord(out) if out else {"content": "✓"}
    return {"type": 4, "data": msg}


def register_commands() -> dict:
    app_id = os.getenv("DISCORD_APPLICATION_ID", "")
    cmd = {"name": COMMAND, "type": 1, "description": "Talk to Jinny, the bookkeeping assistant / คุยกับจินนี่",
           "contexts": [0, 1, 2], "integration_types": [0, 1],
           "options": [
               {"type": 3, "name": "text", "description": "What to do, e.g. help, summary", "required": False},
               {"type": 11, "name": "file", "description": "Receipt / invoice photo or PDF", "required": False}]}
    r = httpx.post(f"{API}/applications/{app_id}/commands", headers=_headers(), json=cmd, timeout=15)
    r.raise_for_status()
    return r.json()


if __name__ == "__main__":  # pragma: no cover
    if len(sys.argv) > 1 and sys.argv[1] == "register":
        print(register_commands())
    else:
        print("usage: python -m app.channels.discord register")
