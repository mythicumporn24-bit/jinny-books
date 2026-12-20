---
description: Walk through the NoonBooks month-end close for a given month (YYYY-MM)
argument-hint: "[YYYY-MM]"
---
Do a month-end close review for NoonBooks for month $ARGUMENTS (if empty, use the previous calendar month).
Use only the `noonbooks` MCP tools. Never claim to issue, confirm, void or lock anything — those are done by the owner in the app.

1. `month_close_check(year, month)` — list every problem (draft receipts, unreviewed expenses, expenses without a receipt, ...).
2. `summary(start, end)` for the month — revenue, expenses, profit, cash in, output/input VAT, WHT.
3. `vat_report(year, month)` — check the sales and purchase tax rows: missing tax IDs, missing tax-invoice numbers, VAT that is not claimable. (VAT applies from the company's VAT effective date.)
4. `expenses_for_month(year, month)` — flag expenses over 1,000 THB with no receipt, odd categories, and payments to individuals/companies that need withholding (ภ.ง.ด.3 / ภ.ง.ด.53).
5. `missing_50_tawi()` — clients who still have to send a 50 ทวิ.
6. `open_invoices()` — anything overdue.

Finish with a short checklist in Thai and English: what the owner must fix before locking the month, what the accountant needs (ภ.พ.30, ภ.ง.ด.3/53, ภ.พ.36 if foreign services), and the filing deadlines. Remind that the accountant has the final say.
