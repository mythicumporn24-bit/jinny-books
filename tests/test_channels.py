"""Telegram / Discord / WhatsApp / email adapters: signatures, message conversion, end-to-end /help."""
import hashlib
import hmac
import json
from email.message import EmailMessage

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import models as m
from app.channels import base, discord, email as email_ch, telegram, whatsapp
from app.routes_channels import router

for _k in ("TELEGRAM_BOT_TOKEN", "DISCORD_BOT_TOKEN", "WHATSAPP_TOKEN", "SMTP_HOST", "IMAP_HOST"):
    import os
    os.environ.pop(_k, None)


@pytest.fixture
def chan_db(db, company, owner):
    for mod in (telegram, discord, whatsapp, email_ch):
        mod.OUTBOX.clear()
    return db


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _link(db, user, channel, ext):
    db.add(m.Identity(user_id=user.id, channel=channel, external_id=ext, private_chat_id=ext))
    db.flush()
    db.expire(user)


# ---- signatures -----------------------------------------------------------
def test_telegram_secret(monkeypatch, api):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s3cret")
    assert telegram.verify_secret("s3cret")
    assert not telegram.verify_secret("nope")
    assert not telegram.verify_secret(None)
    assert api.post("/webhooks/telegram", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "x"}).status_code == 400


def test_whatsapp_hmac(monkeypatch, api):
    body = b'{"entry":[]}'
    sig = "sha256=" + hmac.new(b"appsecret", body, hashlib.sha256).hexdigest()
    assert whatsapp.verify_signature(body, sig, "appsecret")
    assert not whatsapp.verify_signature(body + b" ", sig, "appsecret")
    assert not whatsapp.verify_signature(body, "sha1=abc", "appsecret")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "appsecret")
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "vt")
    assert api.post("/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": "sha256=00"}).status_code == 400
    assert api.post("/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": sig}).status_code == 200
    r = api.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "vt", "hub.challenge": "42"})
    assert r.status_code == 200 and r.text == "42"
    assert api.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "x"}).status_code == 403


def test_discord_ed25519(monkeypatch, api):
    from nacl.signing import SigningKey
    sk = SigningKey.generate()
    pk = sk.verify_key.encode().hex()
    body, ts = b'{"type":1}', "1700000000"
    sig = sk.sign(ts.encode() + body).signature.hex()
    assert discord.verify_signature(body, sig, ts, pk)
    assert not discord.verify_signature(body + b" ", sig, ts, pk)
    assert not discord.verify_signature(body, "zz", ts, pk)
    monkeypatch.setenv("DISCORD_PUBLIC_KEY", pk)
    r = api.post("/webhooks/discord", content=body, headers={"X-Signature-Ed25519": sig, "X-Signature-Timestamp": ts})
    assert r.status_code == 200 and r.json() == {"type": 1}
    r = api.post("/webhooks/discord", content=body, headers={"X-Signature-Ed25519": "00" * 64, "X-Signature-Timestamp": ts})
    assert r.status_code in (400, 401)


# ---- conversion -----------------------------------------------------------
CARD = base.card("Invoice INV-1", ["Total 1,070.00", "Due 2027-01-31"], [("Paid", "pay:1"), ("Remind", "rem:1")],
                 link=("Open", "https://example.com/i/1"))


def test_telegram_convert():
    t = telegram.to_telegram(base.text("hi", [("Yes", "y" * 100)]))
    btn = t["reply_markup"]["inline_keyboard"][0][0]
    assert len(btn["callback_data"].encode()) <= 64
    assert telegram._uncb(btn["callback_data"]) == "y" * 100
    c = telegram.to_telegram(CARD)
    assert c["parse_mode"] == "HTML" and "<b>Invoice INV-1</b>" in c["text"]
    assert c["reply_markup"]["inline_keyboard"][-1][0]["url"] == "https://example.com/i/1"


def test_discord_convert():
    many = base.text("pick", [(f"opt{i}", f"d{i}") for i in range(30)])
    d = discord.to_discord([many, CARD])
    assert len(d["components"]) <= 5 and all(len(r["components"]) <= 5 for r in d["components"])
    assert d["embeds"][0]["title"] == "Invoice INV-1"


def test_whatsapp_convert():
    b = whatsapp.to_whatsapp(base.text("ok?", [("A very long label that exceeds", "a"), ("B", "b")]))
    assert b["interactive"]["type"] == "button"
    assert all(len(x["reply"]["title"]) <= 20 for x in b["interactive"]["action"]["buttons"])
    lst = whatsapp.to_whatsapp(base.text("pick", [(f"o{i}", f"d{i}") for i in range(15)]))
    assert lst["interactive"]["type"] == "list" and len(lst["interactive"]["action"]["sections"][0]["rows"]) == 10
    c = whatsapp.to_whatsapp(CARD)
    assert "https://example.com/i/1" in c["interactive"]["body"]["text"]


def test_email_render_and_parse():
    plain, html_doc = email_ch.render([CARD])
    assert "Invoice INV-1" in plain and "<h3" in html_doc
    em = EmailMessage()
    em["From"] = "Owner <Owner@Example.com>"
    em["Subject"] = "Re: help"
    em.set_content("first line\nsecond")
    em.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="inv.pdf")
    p = email_ch.parse_message(em.as_bytes())
    assert p["sender"] == "owner@example.com" and p["first_line"] == "first line"
    assert p["files"][0][0] == "inv.pdf"


# ---- end to end ---------------------------------------------------------
def test_telegram_help(chan_db, owner):
    _link(chan_db, owner, "telegram", "111")
    telegram.handle_update(chan_db, {"update_id": 1, "message": {
        "message_id": 1, "from": {"id": 111}, "chat": {"id": 111, "type": "private"}, "text": "/help"}})
    assert telegram.OUTBOX and telegram.OUTBOX[-1]["to"] == "111"
    assert telegram.OUTBOX[-1]["messages"][0]["text"]


def test_telegram_group_ignored_unless_addressed(chan_db, owner, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", "jinny_bot")
    assert telegram._addressed("hello everyone", False) == ("hello everyone", False)
    assert telegram._addressed("@jinny_bot help", False) == ("help", True)


def test_discord_help(chan_db, owner):
    _link(chan_db, owner, "discord", "222")
    resp = discord.handle_interaction(chan_db, {"type": 2, "user": {"id": "222"}, "channel_id": "9",
                                                "data": {"name": "jinny", "options": [{"name": "text", "value": "help"}]}})
    assert resp["type"] == 4 and resp["data"]["content"]


def test_whatsapp_help(chan_db, owner):
    _link(chan_db, owner, "whatsapp", "66800000000")
    whatsapp.handle_webhook(chan_db, {"entry": [{"changes": [{"value": {"messages": [
        {"from": "66800000000", "id": "x", "type": "text", "text": {"body": "/help"}}]}}]}]})
    assert whatsapp.OUTBOX and whatsapp.OUTBOX[-1]["to"] == "66800000000"


def test_email_help(chan_db, owner):
    owner.email = "owner@example.com"
    chan_db.flush()
    assert email_ch.handle_email(chan_db, {"sender": "owner@example.com", "subject": "help", "first_line": "",
                                           "files": []})
    assert email_ch.OUTBOX and email_ch.OUTBOX[-1]["to"] == "owner@example.com"
    assert chan_db.query(m.Identity).filter_by(channel="email", external_id="owner@example.com").count() == 1
    assert not email_ch.handle_email(chan_db, {"sender": "stranger@x.com", "subject": "help", "first_line": "",
                                               "files": []})
