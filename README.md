# NoonBooks — bookkeeping + chat assistant "Jinny" (จินนี่) for a small Thai company

NoonBooks is an all-in-one tracker for a small Thai service company: quotations, invoices,
receipts / tax invoices, payments, 50 ทวิ (withholding certificates), expenses and receipts,
VAT, profit, tax estimates, the owner's personal accounts, and weekly reports — driven from a
web app **and** from chat (LINE, Telegram, Discord, WhatsApp or email) through the assistant **Jinny**.

> ⚠️ NoonBooks helps you keep tidy books. It is **not** a substitute for a licensed accountant.
> Every figure, return and deadline must be checked by your accountant before filing.

## Features

- **Documents with Thai rules built in** — QT → INV → RC (receipt / tax invoice issued at payment),
  credit/debit notes against issued tax invoices with a reason, running numbers per type and
  Buddhist year (`INV2570-0001`), Thai baht-text, bilingual TH/EN PDFs with PromptPay QR.
- **VAT switch-over** — the VAT start date is a setting; invoices priced without VAT and paid after
  the start date are flagged for re-issue.
- **Payments & 50 ทวิ** — withholding is worked out from the cash received; Jinny tracks which
  clients still owe a 50 ทวิ certificate and drafts polite reminders. e-Withholding (1%) payments are
  marked "verify on the RD website" instead.
- **Deposits & instalments** — split an invoice into e.g. 50% deposit now and 50% by a set date;
  payments fill instalments in order, and Jinny reminds you of what's due.
- **Cash this month & year rundown** — what has been paid this month, what is still expected, what
  is overdue, and a 12-month view: actual figures for past months and a forecast for future months
  (instalments due, booked jobs not yet invoiced, retainers, average costs).
- **Expenses & receipts inbox** — photo a receipt into chat; input VAT is claimable only with the
  vendor tax ID + tax-invoice number; withholding certificates you issue get their own numbers.
- **Profit, VAT and tax estimate** — monthly P&L, output/input VAT (PP30), WHT payable (PND3/53),
  SME corporate income tax estimate, filing calendar incl. the e-filing extension.
- **Reports** — weekly owner master report, accountant pack (Excel sales/purchase tax reports, PND
  attachments CSV), staff to-do list. Month close/lock.
- **Owner's personal zone** — private income/expense tracker and personal tax estimate.
- **Seats** — owner, staff, accountant + a spare seat you can add later.
- **Smart or simple** — works fully without AI (command rules); add an `ANTHROPIC_API_KEY` to let
  Jinny understand free text and read receipts with Claude. Optional Claude Code (MCP) plug-in.

## Screenshots

_Coming soon._

## Quick start (local)

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # WeasyPrint needs pango: apt install libpango-1.0-0 libpangoft2-1.0-0
cp .env.example .env                     # edit values
export $(grep -v '^#' .env | xargs)
uvicorn app.main:app --reload
```

Open `http://localhost:8000/setup/<OWNER_SETUP_TOKEN>` to create the owner account.

Run the tests: `pytest -q` (CI runs them on GitHub Actions on every push).

Docker: `docker build -t noonbooks . && docker run -p 8000:8000 -v noonbooks-data:/data --env-file .env noonbooks`

## Docs

- [Run it free on a Mac](docs/RUN_ON_MAC.md)
- [Deploying (Render / Fly / Railway) + LINE setup](docs/DEPLOY.md)
- [คู่มือการใช้งาน (ภาษาไทย) สำหรับพนักงานและนักบัญชี](docs/USER_GUIDE_TH.md)
- [Thai accounting rules the system follows](docs/ACCOUNTING_RULES.md)
- [Messaging apps: LINE, Telegram, Discord, WhatsApp, email](docs/CHANNELS.md)
- [Smart mode (Claude) and the Claude Code plug-in](docs/AI_AND_CLAUDE_CODE.md)

## Disclaimer

Tax rates, forms and deadlines change. The rules in this software are a best-effort summary as of
late 2026 and are provided without warranty. Always confirm with your accountant and the Revenue
Department (rd.go.th).
