# Thai accounting & tax rules NoonBooks follows

**Important:** this is a best-effort summary (as of December 2026) used to design the software. It is
not tax advice. **The company's accountant must confirm every rule, rate and deadline**, and the
Revenue Department (RD, rd.go.th) and Department of Business Development (DBD) are the final authority.
Rates and dates are stored as settings/constants so they can be changed when the law changes.

## 1. Documents and numbering

| Code | Thai | When |
|---|---|---|
| QT | ใบเสนอราคา | Price offer. No tax effect. |
| INV | ใบแจ้งหนี้ / ใบวางบิล | Billing request. **Not** a tax invoice. |
| RC | ใบเสร็จรับเงิน / ใบกำกับภาษี | Issued **when payment is received** (tax point for services, Revenue Code s.78/1). Once VAT registered this is a full tax invoice (s.86/4). Before registration it is a plain receipt. |
| CN / DN | ใบลดหนี้ / ใบเพิ่มหนี้ | Adjust an *issued* tax invoice, must reference it and state the reason (s.86/9, 86/10). |

- Running numbers per document type and Buddhist-era year, no gaps: `INV2570-0001`.
- Staff may draft; only the owner confirms (assigns a number) or voids.
- An issued document is never edited. Mistakes: void with a reason (the number stays in the sales tax
  report with zero value) and issue a replacement that says which number it replaces, or use CN/DN.
- A full tax invoice needs: the words "ใบกำกับภาษี", seller name/address/tax ID/branch, buyer
  name/address/**tax ID and branch** (for VAT-registered business buyers), number, date, description,
  value, VAT shown separately. The system refuses to issue an RC with VAT for a business client without a tax ID.

## 2. VAT (ภาษีมูลค่าเพิ่ม)

- Registration is required once turnover exceeds **1.8 million baht per year**. The company is VAT
  registered from the **effective date in Settings** (example: 2027-01-01).
- Rate **7%** (setting; the legal rate is 10% reduced to 7% by decree, renewed periodically).
- Services: VAT is due on the date payment is received. An invoice issued before registration
  without VAT but paid after the effective date must be re-issued with VAT (the system blocks the payment and says so).
- Input VAT can be claimed only with a proper tax invoice from a VAT-registered vendor (vendor tax ID + tax-invoice
  number) dated on/after our VAT effective date. Others are recorded as cost, not claimable.
- Monthly return **ภ.พ.30 (PP30)**: output VAT − input VAT, due the 15th of the following month.
- Paying foreign online services (Meta/Google ads, Canva...): self-assess VAT on **ภ.พ.36 (PP36)**
  by the 7th of the next month (claimable as input VAT next month). Where the foreign provider is
  registered under Thai e-Service VAT and charges VAT, follow the accountant's guidance.
- Reports: รายงานภาษีขาย / รายงานภาษีซื้อ (sales/purchase tax reports) are exported monthly in Excel.

## 3. Withholding tax (ภาษีหัก ณ ที่จ่าย)

**When clients pay us** — the client withholds and must give us a **หนังสือรับรองการหักภาษี ณ ที่จ่าย (50 ทวิ)**:
- Common rates (on the amount before VAT): services/production **3%**, advertising **2%**, rent 5%,
  transport 1%, prizes 5%. The system works out the rate from the cash actually received and snaps it to
  1 / 1.5 / 2 / 3 / 5%.
- Status per payment: `pending` → `received`. Jinny lists clients who still owe a 50 ทวิ and drafts reminders.
- **e-Withholding (e-WHT)**: when the client pays via a bank's e-WHT service (reduced rate **1%** under the
  current measure), there is **no paper certificate**; the bank sends the data to RD. Status
  `e_wht_verify` — check the credit on the RD e-WHT system (efiling.rd.go.th) instead of chasing paper.
  The accountant should confirm the e-WHT period/rate still applies.
- Withheld tax is a **credit against the company's corporate income tax** (PND50/51) — keep every 50 ทวิ.

**When we pay others** — we withhold and issue 50 ทวิ (numbered `WHT2570-0001`):
- Individuals → **ภ.ง.ด.3 (PND3)**; companies → **ภ.ง.ด.53 (PND53)**; salaries → ภ.ง.ด.1; foreign
  payees → ภ.ง.ด.54. Due the **7th** of the following month. CSV attachments are exported for the accountant.

## 4. Filing calendar

| Return | What | Paper deadline | e-filing |
|---|---|---|---|
| PND3 / PND53 | WHT we withheld | 7th of next month | +8 days* |
| PP36 / PND54 | Foreign services | 7th of next month | +8 days* |
| PND1 + SSO | Payroll (if any) | 7th / 15th of next month | +8 days* (PND1) |
| PP30 | VAT | 15th of next month | +8 days* |
| PND51 | Half-year corporate tax | within 2 months after first 6 months (31 Aug for calendar year) | +8 days* |
| PND50 | Annual corporate tax | within **150 days** after year end | +8 days* |
| AGM / DBD | Shareholders approve audited statements within 4 months; file with DBD within 1 month after | — | — |

\* The 8-day e-filing extension comes from a Royal Decree / ministerial measure that is renewed from time to
time. The system stores its expiry as a **setting** (`efile extension until`, default **31 Jan 2027**);
after that date only the paper deadlines are shown until the accountant updates the setting.

## 5. Corporate income tax estimate

- SME rates (paid-up capital ≤ 5 M baht **and** revenue ≤ 30 M baht): 0% on the first 300,000 of net profit,
  15% on 300,001–3,000,000, 20% above. Otherwise 20% flat.
- Estimate = net profit × rate − WHT credits − PND51 paid. Real taxable profit needs the accountant's
  adjustments (non-deductible expenses, depreciation, etc.).
- Personal tax (owner zone) uses the progressive PIT table with the basic allowances — again an estimate.

## 6. Month close

1. All payments recorded and receipts/tax invoices **issued** (no draft RC in the month — the system refuses to lock).
2. Expenses reviewed by the accountant (claimable VAT yes/no), receipts attached, inbox empty.
3. Export sales/purchase tax reports + PND attachments; file PP30 / PND3 / PND53.
4. Lock the month. Locked months reject new or changed records; only the owner can unlock (logged in the audit trail).

## 7. Record keeping

- Keep accounting records, tax invoices, receipts, 50 ทวิ and supporting documents for **at least 5 years**
  from the filing date (RD may extend to 7 years; the Accounting Act also requires 5 years).
- Every change is written to an audit log (who, what, when, from which chat or the web).
- Files are stored under `FILES_DIR`; back them up together with the database.

## 8. Things the accountant must confirm for this company

- VAT effective date and that PP30 starts from that month.
- Which clients use e-Withholding and at what rate.
- WHT rates for each service type you sell (production vs advertising).
- Whether the SME rate applies (paid-up capital, revenue).
- e-filing extension end date.
- Chart of accounts mapping of expense categories.
