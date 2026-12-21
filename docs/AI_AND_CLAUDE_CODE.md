# Smart mode, dumb mode and Claude Code

NoonBooks and its chat assistant **จินนี่ / Jinny** work fully **without any AI**. Claude is an optional add-on.

## Dumb mode (default, free)
- Commands (`/invoice`, `/paid`, `/expense`, `/missing50`, ...) and tap-buttons, in Thai or English.
- Photos: Jinny asks "is this a receipt / slip / 50 ทวิ?" with buttons and files it.
- Schedules (`app/scheduler.py`, Asia/Bangkok):
  - Monday `WEEKLY_REPORT_HOUR` (default 09:00): owner master report, accountant report (+ "accounting" groups),
    staff report (+ "jobs"/"staff" groups), short digest to "summary" groups (no profit numbers).
  - Daily 08:00 recurring invoice drafts → owner confirm card; 09:00 overdue invoices (when the list changes, or
    Mondays) and drafts waiting > 1 day → owner; 09:30 tax deadline reminders 3 days before → owner + accountant;
    10:00 50 ทวิ chaser (pending > 7 days, at most weekly per payment; e-Withholding clients → "check RD e-WHT").
- Run jobs by hand: `python -m app.cli run-weekly`, `python -m app.cli run-daily`.

## Smart mode (Claude API)
Enable with environment variables:
```
ANTHROPIC_API_KEY=sk-ant-...
CLAUDE_MODEL=claude-sonnet-5-5   # default; claude-haiku-5-5 is cheaper
AI_MODE=on                       # set AI_MODE=off to switch smart mode off without removing the key
```
What changes:
- Free text ("ทำใบแจ้งหนี้ให้ ABC ค่าวิดีโอ 20,000") → Claude picks a tool that maps 1:1 to a bot command, so
  permissions and the **draft → owner confirm** rule are enforced in the same code. Claude never issues or voids.
- Photos/PDFs → Claude classifies (slip / receipt / 50 ทวิ) and reads amount, date, vendor, tax ID, tax-invoice no.,
  VAT, bank ref. It proposes the action with buttons (match slip to invoice, "Save expense" from receipt, match 50 ทวิ).
- Owner's weekly report gets 3 short AI insights at the end.
- Any API error → falls back to dumb mode silently.

### Cost
Pricing is per million input/output tokens and changes over time — check the official page:
[Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing) /
[claude.com/pricing](https://claude.com/pricing). A typical chat command is ~1–3k input tokens and a few hundred
output tokens; a receipt photo is ~1.5k image tokens. For a 3–4 person company (tens of messages and receipts a day)
expect a few US dollars a month on Sonnet, less on Haiku. Set a monthly spend limit in the Claude Console.

### Reading receipts

`app/receipt_reader.py` fills in the expense form from a photo or PDF (web: Expenses → Snap a receipt, or the
receipt inbox; chat: send a photo and tap Receipt). It tries, in order:

1. Claude (smart mode) for photos and PDFs.
2. The text inside a PDF (e-Tax invoices and most supplier PDFs), read with pypdf. No AI needed.
3. Tesseract OCR for photos, if `tesseract` with Thai data (`tha`) is installed. The Docker image includes it.
   On a Mac with the micromamba env: `micromamba install -p ~/JinnyBooks/env -c conda-forge tesseract`, then put
   `tha.traineddata` from github.com/tesseract-ocr/tessdata_fast into the env's `share/tessdata`.

Steps 2 and 3 use a rule-based Thai/English parser (totals, VAT, dates in BE or CE, tax IDs, invoice numbers).
A person always checks and saves.

## Claude Code / Claude Desktop plug-in (MCP)
`app/mcp_server.py` is an MCP server (stdio). Install the optional package: `pip install mcp` (works with mcp 1.x
`FastMCP` and 2.x `MCPServer`).

Tools — read-only: `summary`, `open_invoices`, `missing_50_tawi`, `expenses_for_month`, `tax_estimate`,
`vat_report`, `month_close_check`, `search_clients`. Draft-only writes: `draft_invoice`, `log_expense`, enabled only
when `MCP_ACT_AS_USER_ID` is an active owner/staff user id.

Run manually: `python -m app.mcp_server`. Claude Code plugin: see `claude-plugin/` (`/month-close`, `/weekly-review`).
Claude Desktop: add to `claude_desktop_config.json`:
```json
{"mcpServers": {"noonbooks": {"command": "/path/to/noonbooks/.venv/bin/python", "args": ["-m", "app.mcp_server"],
  "cwd": "/path/to/noonbooks", "env": {"DATABASE_URL": "sqlite:////path/to/noonbooks/data/books.db"}}}}
```
Everything Claude produces is a draft or a suggestion; the accountant reviews the books before filing.
