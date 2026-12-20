import datetime as dt
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app import ai, bot, scheduler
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


@pytest.fixture
def people(db, owner, staff, accountant):
    link(db, owner, "UOWN")
    link(db, staff, "USTF")
    link(db, accountant, "UACC")
    db.add(m.ChatGroup(channel="line", external_id="GACC", purpose="accounting"))
    db.add(m.ChatGroup(channel="line", external_id="GJOB", purpose="jobs"))
    db.add(m.ChatGroup(channel="line", external_id="GSUM", purpose="summary"))
    db.flush()
    return owner, staff, accountant


def _targets():
    return {o["to"] for o in line.OUTBOX if o["kind"] == "push"}


def _paid_invoice(db, owner, client, received):
    inv = s.create_document(db, owner, m.INV, client, [("Video", Decimal(1), Decimal("10000"))],
                            issue_date=received, wht_rate=Decimal("3"))
    s.confirm_document(db, owner, inv)
    p = s.record_payment(db, owner, inv, inv.net_expected, received_date=received)
    db.flush()
    return inv, p


def test_weekly_reports_reach_everyone(db, people, client):
    sent = scheduler.run_weekly_reports(db, dt.date(2026, 12, 21))
    assert sent["owner"] == 1 and sent["accountant"] == 2 and sent["staff"] == 2 and sent["summary"] == 1
    assert {"UOWN", "USTF", "UACC", "GACC", "GJOB", "GSUM"} <= _targets()


def test_tawi50_chaser(db, people, client):
    owner = people[0]
    _inv, p = _paid_invoice(db, owner, client, dt.date(2026, 12, 1))
    assert p.tawi50_status in ("pending", "e_wht_verify")
    n = scheduler.run_tawi50_chaser(db, dt.date(2026, 12, 20))
    assert n == 1 and "GJOB" in _targets()
    assert p.tawi50_last_reminded == dt.date(2026, 12, 20)
    line.OUTBOX.clear()
    assert scheduler.run_tawi50_chaser(db, dt.date(2026, 12, 22)) == 0  # not again within 7 days
    assert scheduler.run_tawi50_chaser(db, dt.date(2026, 12, 28)) == 1


def test_recurring_and_daily(db, people, client):
    db.add(m.RecurringInvoice(client_id=client.id, description="Retainer", amount=Decimal("5000"), day_of_month=5))
    db.flush()
    assert scheduler.run_recurring_invoices(db, dt.date(2026, 12, 4)) == 0
    assert scheduler.run_recurring_invoices(db, dt.date(2026, 12, 5)) == 1
    assert scheduler.run_recurring_invoices(db, dt.date(2026, 12, 5)) == 0  # once per month
    doc = db.query(m.Document).filter_by(status="draft").one()
    assert doc.total > 0 and "UOWN" in _targets()
    out = scheduler.run_daily(db, dt.date(2026, 12, 6))
    assert set(out) == {"recurring", "overdue", "tawi50", "deadlines"}


def test_deadline_reminder(db, people):
    # some deadline exists in the next 45 days; pick its date minus 3
    from app import tax
    co = s.get_company(db)
    ds = tax.upcoming_deadlines(dt.date(2027, 2, 1), co, False, days=60)
    assert ds, "expected at least one filing deadline"
    d = ds[0]
    assert scheduler.run_deadline_reminders(db, d.efile_due - dt.timedelta(days=3)) >= 1
    assert "UOWN" in _targets() and "UACC" in _targets()


def test_ai_disabled_without_key(db, people, monkeypatch):
    monkeypatch.setattr(ai.settings, "anthropic_api_key", "")
    assert ai.enabled() is False
    assert ai.insight("x", "en") is None
    ctx = bot.Ctx(db, "line", "UOWN", "UOWN", True, "UOWN")
    bot.on_text(ctx, "hello there jinny")
    assert ctx.out  # dumb mode still answers


def test_tool_command_mapping():
    assert ai.tool_command("draft_invoice", {"client": "ACME", "description": "Reel", "amount": 15000}) == \
        ("invoice", "ACME | Reel | 15000")
    assert ai.tool_command("record_payment", {"invoice_no": "INV2569-0001", "cash_received": 9700}) == \
        ("paid", "INV2569-0001 9700")
    assert ai.tool_command("personal_entry", {"kind": "income", "amount": 500, "note": "gift"}) == ("me", "+500 gift")


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)


def test_free_text_drafts_invoice(db, people, client, monkeypatch):
    monkeypatch.setattr(ai.settings, "anthropic_api_key", "sk-test")
    monkeypatch.delenv("AI_MODE", raising=False)
    tool_use = SimpleNamespace(type="tool_use", id="tu1", name="draft_invoice",
                               input={"client": "Fake Client", "description": "TikTok video", "amount": 20000})
    tool_use.model_dump = lambda exclude_none=True: {"type": "tool_use", "id": "tu1", "name": "draft_invoice",
                                                     "input": tool_use.input}
    final = SimpleNamespace(type="text", text="Draft ready for the owner to confirm.")
    fake = FakeClient([SimpleNamespace(content=[tool_use]), SimpleNamespace(content=[final])])
    monkeypatch.setattr(ai, "client", lambda: fake)
    assert ai.enabled()
    ctx = bot.Ctx(db, "line", "USTF", "USTF", True, "USTF")
    bot.on_text(ctx, "ทำใบแจ้งหนี้ให้ Fake Client ค่าวิดีโอ TikTok 20000")
    docs = db.query(m.Document).filter_by(doc_type=m.INV).all()
    assert len(docs) == 1 and docs[0].status == "draft" and docs[0].subtotal == Decimal("20000")
    assert len(fake.calls) == 2
    assert fake.calls[1]["messages"][-1]["content"][0]["type"] == "tool_result"
    assert "confirm" in json.dumps(ctx.out)


def test_free_text_api_error_falls_back(db, people, monkeypatch):
    monkeypatch.setattr(ai.settings, "anthropic_api_key", "sk-test")

    def boom():
        raise RuntimeError("network")
    monkeypatch.setattr(ai, "client", boom)
    ctx = bot.Ctx(db, "line", "UOWN", "UOWN", True, "UOWN")
    ai.handle_free_text(ctx, "hi")
    assert ctx.out


def test_aiexp_action_creates_expense(db, people, monkeypatch):
    owner = people[0]
    item = s.add_to_inbox(db, owner, "uploads/x.jpg")
    item.extracted = json.dumps({"kind": "receipt", "amount": 1070, "vat_amount": 70, "vendor": "Shop",
                                 "date": "2026-12-10"})
    db.flush()
    ctx = bot.Ctx(db, "line", "UOWN", "UOWN", True, "UOWN")
    assert ai.on_action(ctx, f"aiexp:{item.id}") is True
    assert item.expense_id
    e = db.get(m.Expense, item.expense_id)
    assert e.total == Decimal("1070.00") and e.vendor == "Shop"
    assert ai.on_action(ctx, "confirm:1") is False


def test_mcp_plain_functions(db, people, client, monkeypatch):
    from app import mcp_server
    db.commit()
    assert json.loads(mcp_server.open_invoices()) == []
    assert "revenue" in json.loads(mcp_server.summary("2026-12-01", "2026-12-31"))
    monkeypatch.delenv("MCP_ACT_AS_USER_ID", raising=False)
    with pytest.raises(PermissionError):
        mcp_server.draft_invoice("Fake Client", "x", 100)
    monkeypatch.setenv("MCP_ACT_AS_USER_ID", str(people[1].id))
    out = json.loads(mcp_server.draft_invoice("Fake Client", "Reel", 1000))
    assert out["status"] == "draft"
