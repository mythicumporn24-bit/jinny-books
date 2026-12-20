"""Background jobs: weekly reports, 50 ทวิ chaser, overdue reminders, recurring invoices, tax deadlines.

Each job is a plain function `run_x(db, today)` so tests and the CLI can call it directly.
The `_job` wrapper opens its own session, commits, and never lets an exception kill the scheduler.
"""
from __future__ import annotations

import datetime as dt
import logging
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import channels
from . import models as m
from . import reports
from . import services as svc
from .channels import base
from .config import settings
from .i18n import t
from .money import fmt

log = logging.getLogger(__name__)
_scheduler = None


def today_bkk() -> dt.date:
    return dt.datetime.now(ZoneInfo(settings.timezone)).date()


def _users(db: Session, role: str) -> list[m.User]:
    return list(db.scalars(select(m.User).where(m.User.role == role, m.User.active.is_(True))).all())


def _groups(db: Session, *purposes: str) -> list[m.ChatGroup]:
    return list(db.scalars(select(m.ChatGroup).where(m.ChatGroup.purpose.in_(purposes),
                                                     m.ChatGroup.active.is_(True))).all())


def _push_users(users, make) -> int:
    n = 0
    for u in users:
        if channels.push_to_user(u, [base.text(make(u.lang))]):
            n += 1
    return n


def _push_groups(groups, make) -> int:
    for g in groups:
        channels.push_to_group(g, [base.text(make(g.lang))])
    return len(groups)


# ---------------------------------------------------------------------------
def run_weekly_reports(db: Session, today: dt.date | None = None) -> dict:
    today = today or today_bkk()
    from . import ai
    sent = {"owner": 0, "accountant": 0, "staff": 0, "summary": 0}

    def owner_text(lang):
        txt = reports.owner_weekly_report(db, lang, today)
        if ai.enabled():
            extra = ai.insight(txt, lang)
            if extra:
                txt += f"\n\n{t('ai_insight_title', lang)}\n{extra}"
        return txt

    sent["owner"] = _push_users(_users(db, m.OWNER), owner_text)
    acc = lambda lang: reports.accountant_weekly_report(db, lang, today)  # noqa: E731
    sent["accountant"] = _push_users(_users(db, m.ACCOUNTANT), acc) + _push_groups(_groups(db, "accounting"), acc)
    stf = lambda lang: reports.staff_weekly_report(db, lang, today)  # noqa: E731
    sent["staff"] = _push_users(_users(db, m.STAFF), stf) + _push_groups(_groups(db, "jobs", "staff"), stf)

    def digest(lang):
        s = reports.summarize(db, today - dt.timedelta(days=7), today)
        owed = svc.open_invoices(db)
        return (f"{t('sched_digest_title', lang)}\n• {t('cash_in', lang)}: {fmt(s.cash_in)}\n"
                f"• {t('sched_overdue_title', lang)}: {sum(1 for i, _ in owed if i.due_date and i.due_date < today)}\n"
                f"• 50 ทวิ: {len(svc.missing_tawi50(db))}")
    sent["summary"] = _push_groups(_groups(db, "summary"), digest)
    return sent


def run_tawi50_chaser(db: Session, today: dt.date | None = None) -> int:
    today = today or today_bkk()
    company = svc.get_company(db)
    due = []
    for p in svc.missing_tawi50(db):
        if p.received_date > today - dt.timedelta(days=7):
            continue
        if p.tawi50_last_reminded and p.tawi50_last_reminded > today - dt.timedelta(days=7):
            continue
        due.append(p)
    if not due:
        return 0
    paper = [p for p in due if p.tawi50_status == "pending"]
    ewht = [p for p in due if p.tawi50_status == "e_wht_verify"]

    def make(lang):
        out = []
        if paper:
            out.append(t("sched_tawi_title", lang))
            for p in paper:
                inv = p.invoice.number if p.invoice else "-"
                out.append(f"• {p.client.name} · {inv} · {fmt(p.wht_amount)} ({p.received_date:%d/%m/%Y})")
            out.append("")
            out.append(reports.tawi50_request_text(paper[0], company))
        if ewht:
            out.append(t("sched_ewht_title", lang))
            out += [f"• {p.client.name} · {fmt(p.wht_amount)} ({p.received_date:%d/%m/%Y})" for p in ewht]
        return "\n".join(out)
    targets = _groups(db, "jobs", "staff")
    if targets:
        _push_groups(targets, make)
    else:
        _push_users(_users(db, m.STAFF) or _users(db, m.OWNER), make)
    for p in due:
        p.tawi50_last_reminded = today
    return len(due)


def run_overdue_reminder(db: Session, today: dt.date | None = None) -> dict:
    """Overdue invoices -> staff/jobs groups only when the list changed (or on Mondays);
    drafts waiting more than a day -> owners."""
    today = today or today_bkk()
    overdue = [(i, b) for i, b in svc.open_invoices(db) if i.due_date and i.due_date < today]
    key = ",".join(str(i.id) for i, _ in overdue)
    last = db.scalar(select(m.AuditLog).where(m.AuditLog.action == "sched_overdue").order_by(m.AuditLog.id.desc()))
    sent_overdue = 0
    if overdue and (last is None or last.detail != key or today.weekday() == 0):
        def make(lang):
            return t("sched_overdue_title", lang) + "\n" + "\n".join(
                f"• {i.client.name} · {i.number} · {fmt(b)} ({(today - i.due_date).days}d)" for i, b in overdue)
        targets = _groups(db, "jobs", "staff")
        sent_overdue = _push_groups(targets, make) if targets else _push_users(_users(db, m.STAFF), make)
        svc.audit(db, None, "sched_overdue", "document", None, key, "scheduler")
    cutoff = m.now() - dt.timedelta(days=1)
    drafts = db.scalars(select(m.Document).where(m.Document.status == "draft", m.Document.created_at < cutoff)).all()
    sent_drafts = 0
    if drafts:
        sent_drafts = _push_users(_users(db, m.OWNER), lambda lang: t("sched_drafts_waiting", lang, n=len(drafts)))
    return {"overdue": sent_overdue, "drafts": sent_drafts}


def _draft_card(doc: m.Document, lang: str) -> dict:
    from .web_links import pdf_link
    body = t("bot_draft_ready", lang, doc=t(f"doc_{doc.doc_type}", lang), client=doc.client.name,
             sub=fmt(doc.subtotal), vat=fmt(doc.vat_amount), total=fmt(doc.total), wht=fmt(doc.wht_amount),
             net=fmt(doc.net_expected)).split("\n")
    return base.card(f"{t('sched_recurring_title', lang)} · {doc.label}", body,
                     [(t("bot_confirm_btn", lang), f"confirm:{doc.id}"), (t("bot_discard_btn", lang), f"discard:{doc.id}")],
                     link=(t("download_pdf", lang), pdf_link(doc)))


def run_recurring_invoices(db: Session, today: dt.date | None = None) -> int:
    today = today or today_bkk()
    import calendar
    last_day = calendar.monthrange(today.year, today.month)[1]
    made = 0
    for r in db.scalars(select(m.RecurringInvoice).where(m.RecurringInvoice.active.is_(True))).all():
        if min(r.day_of_month, last_day) != today.day:
            continue
        if r.last_run and (r.last_run.year, r.last_run.month) == (today.year, today.month):
            continue
        doc = svc.create_document(db, None, m.INV, r.client, [(r.description, Decimal(1), r.amount)],
                                  issue_date=today, source="scheduler")
        r.last_run = today
        db.flush()
        for owner in _users(db, m.OWNER):
            channels.push_to_user(owner, [_draft_card(doc, owner.lang)])
        made += 1
    return made


def run_deadline_reminders(db: Session, today: dt.date | None = None, days_before: int = 3) -> int:
    today = today or today_bkk()
    from . import tax
    company = svc.get_company(db)
    has_wht = db.scalar(select(m.Expense.id).where(m.Expense.wht_amount > 0).limit(1)) is not None
    target = today + dt.timedelta(days=days_before)
    hits = [d for d in tax.upcoming_deadlines(today, company, has_wht, days=days_before + 1) if d.efile_due == target]
    if not hits:
        return 0

    def make(lang):
        return "\n".join(t("sched_deadline", lang, days=days_before, form=d.form,
                           label=d.label_th if lang == "th" else d.label_en, period=d.period,
                           due=f"{d.efile_due:%d/%m/%Y}") for d in hits)
    _push_users(_users(db, m.OWNER) + _users(db, m.ACCOUNTANT), make)
    return len(hits)


def run_daily(db: Session, today: dt.date | None = None) -> dict:
    today = today or today_bkk()
    return {"recurring": run_recurring_invoices(db, today), "overdue": run_overdue_reminder(db, today),
            "tawi50": run_tawi50_chaser(db, today), "deadlines": run_deadline_reminders(db, today)}


# ---------------------------------------------------------------------------
def _job(fn):
    def wrapper():
        from .db import SessionLocal
        db = SessionLocal()
        try:
            fn(db, today_bkk())
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
            log.exception("scheduled job %s failed", fn.__name__)
        finally:
            db.close()
    wrapper.__name__ = fn.__name__
    return wrapper


def start():
    """Start the background scheduler (idempotent). Returns the scheduler or None."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        log.warning("APScheduler not installed; scheduled messages are off")
        return None
    tz = ZoneInfo(settings.timezone)
    s = BackgroundScheduler(timezone=tz)
    s.add_job(_job(run_weekly_reports), CronTrigger(day_of_week="mon", hour=settings.weekly_report_hour, minute=0, timezone=tz),
              id="weekly_reports", replace_existing=True, misfire_grace_time=3600)
    s.add_job(_job(run_recurring_invoices), CronTrigger(hour=8, minute=0, timezone=tz), id="recurring", replace_existing=True)
    s.add_job(_job(run_overdue_reminder), CronTrigger(hour=9, minute=0, timezone=tz), id="overdue", replace_existing=True)
    s.add_job(_job(run_deadline_reminders), CronTrigger(hour=9, minute=30, timezone=tz), id="deadlines", replace_existing=True)
    s.add_job(_job(run_tawi50_chaser), CronTrigger(hour=10, minute=0, timezone=tz), id="tawi50", replace_existing=True)
    from .channels import email as email_channel
    if email_channel.inbox_enabled():
        from apscheduler.triggers.interval import IntervalTrigger

        def _poll(db, _today):
            email_channel.poll_inbox(db)
        _poll.__name__ = "poll_email"
        s.add_job(_job(_poll), IntervalTrigger(minutes=5), id="email_inbox", replace_existing=True)
    s.start()
    _scheduler = s
    return s


def shutdown():
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
