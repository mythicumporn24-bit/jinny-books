import base64
import hashlib
import hmac
import json

import pytest

from app import bot
from app import models as m
from app import services as s
from app.channels import line


@pytest.fixture(autouse=True)
def clear_outbox():
    line.OUTBOX.clear()
    yield
    line.OUTBOX.clear()


def link(db, user, ext):
    return s.link_account(db, user.link_code, "line", ext, private_chat_id=ext)


def say(db, ext, text, chat=None):
    """Send text as LINE user `ext`; private chat unless `chat` (a group id) is given."""
    ctx = bot.Ctx(db, "line", ext, chat or ext, chat is None, ext if chat is None else None)
    bot.on_text(ctx, text)
    return ctx, json.dumps(ctx.out, ensure_ascii=False)


def act(db, ext, data):
    ctx = bot.Ctx(db, "line", ext, ext, True, ext)
    bot.on_action(ctx, data)
    return ctx, json.dumps(ctx.out, ensure_ascii=False)


def test_link_and_unknown(db, owner):
    _, out = say(db, "U1", "/help")
    assert "/link" in out  # unknown user is told to link
    _, out = say(db, "U1", f"/link {owner.link_code}")
    assert "Owner" in out
    assert s.user_by_identity(db, "line", "U1").id == owner.id
    _, out = say(db, "U1", "/help")
    assert out != "[]"


def test_bad_code(db, owner):
    _, out = say(db, "U9", "/link 000000x")
    assert "code" in out.lower() or "รหัส" in out


def test_client_invoice_confirm_flow(db, owner, staff):
    link(db, owner, "UOWN")
    link(db, staff, "USTF")
    _, out = say(db, "USTF", "/client Bot Client Co | 0000000000003 | 1 Fake Rd")
    assert "Bot Client Co" in out
    _, out = say(db, "USTF", "/invoice Bot Client Co | 2 Reels | 60000")
    doc = db.query(m.Document).filter_by(doc_type=m.INV).one()
    assert doc.status == "draft" and doc.subtotal == 60000
    # owner receives the card privately
    assert any(o["kind"] == "push" and o["to"] == "UOWN" for o in line.OUTBOX)
    _, out = act(db, "USTF", f"confirm:{doc.id}")
    assert doc.status == "draft"
    _, out = act(db, "UOWN", f"confirm:{doc.id}")
    assert doc.status == "issued" and doc.number.startswith("INV")
    # payment: net of 2% WHT (no VAT before 2027)
    _, out = say(db, "USTF", f"/paid {doc.number} 58800")
    p = db.query(m.Payment).one()
    assert p.wht_amount == 1200 and p.tawi50_status == "pending"
    _, out = say(db, "USTF", "/missing50")
    assert "Bot Client Co" in out
    _, out = say(db, "USTF", "/got50 Bot Client")
    assert p.tawi50_status == "received"


def test_expense(db, staff):
    link(db, staff, "USTF")
    _, out = say(db, "USTF", "/expense 1500 Grab travel")
    e = db.query(m.Expense).one()
    assert e.total == 1500


def test_groups(db, owner, staff):
    link(db, owner, "UOWN")
    link(db, staff, "USTF")
    _, out = say(db, "USTF", "/help", chat="Cgroup1")
    assert "/register" in out
    _, out = say(db, "USTF", "/register jobs", chat="Cgroup1")
    assert db.query(m.ChatGroup).count() == 0
    _, out = say(db, "UOWN", "/register jobs", chat="Cgroup1")
    g = db.query(m.ChatGroup).one()
    assert g.purpose == "jobs"
    _, out = say(db, "UOWN", "/summary", chat="Cgroup1")
    assert "private" in out.lower() or "ส่วนตัว" in out
    _, out = say(db, "UOWN", "/me 250 food lunch", chat="Cgroup1")
    assert db.query(m.PersonalEntry).count() == 0


def test_me_owner_private_only(db, owner, staff):
    link(db, owner, "UOWN")
    link(db, staff, "USTF")
    say(db, "UOWN", "/me 250 food lunch")
    assert db.query(m.PersonalEntry).count() == 1
    say(db, "USTF", "/me 250 food lunch")
    assert db.query(m.PersonalEntry).count() == 1


def test_line_webhook_end_to_end(db, owner, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import settings
    from app.main import app

    secret = "test-line-secret"
    monkeypatch.setenv("LINE_CHANNEL_SECRET", secret)
    monkeypatch.setattr(settings, "line_channel_secret", secret)
    monkeypatch.setattr(settings, "line_channel_token", "")
    code = owner.link_code
    db.commit()
    payload = {"events": [{"type": "message", "replyToken": "rt1",
                           "source": {"type": "user", "userId": "UWEB"},
                           "message": {"type": "text", "id": "1", "text": f"/link {code}"}}]}
    body = json.dumps(payload).encode()
    sig = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
    with TestClient(app) as tc:
        r = tc.post("/webhooks/line", content=body, headers={"x-line-signature": "bad"})
        assert r.status_code == 400
        r = tc.post("/webhooks/line", content=body,
                    headers={"x-line-signature": sig, "content-type": "application/json"})
        assert r.status_code == 200
    replies = [o for o in line.OUTBOX if o["kind"] == "reply" and o["token"] == "rt1"]
    assert replies
    db.expire_all()
    assert s.user_by_identity(db, "line", "UWEB").id == owner.id
