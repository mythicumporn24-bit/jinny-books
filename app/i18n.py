"""Thai / English text. Add a key here once and use t('key', lang) everywhere."""

STRINGS: dict[str, tuple[str, str]] = {
    # key: (thai, english)
    "app_name": ("สมุดบัญชี", "Books"),
    "overview": ("ภาพรวม", "Overview"),
    "jobs": ("งาน", "Jobs"),
    "documents": ("เอกสาร", "Documents"),
    "income": ("รายรับ", "Income"),
    "expenses": ("ค่าใช้จ่าย", "Expenses"),
    "profit": ("กำไร", "Profit"),
    "profit_loss": ("กำไรขาดทุน", "Profit & loss"),
    "tax": ("ภาษี", "Tax"),
    "tawi50": ("50 ทวิ", "50 Tawi"),
    "reports": ("รายงาน", "Reports"),
    "clients": ("ลูกค้า", "Clients"),
    "team": ("ทีมและตั้งค่า", "Team & settings"),
    "activity": ("ประวัติการทำงาน", "Activity log"),
    "logout": ("ออกจากระบบ", "Log out"),
    "switch_lang": ("English", "ภาษาไทย"),
    "save": ("บันทึก", "Save"),
    "add": ("เพิ่ม", "Add"),
    "edit": ("แก้ไข", "Edit"),
    "delete": ("ลบ", "Delete"),
    "cancel": ("ยกเลิก", "Cancel"),
    "confirm": ("ยืนยัน", "Confirm"),
    "confirm_issue": ("ยืนยันและออกเลขที่", "Confirm and issue"),
    "void": ("ยกเลิกเอกสาร", "Void"),
    "download_pdf": ("ดาวน์โหลด PDF", "Download PDF"),
    "date": ("วันที่", "Date"),
    "due_date": ("ครบกำหนด", "Due date"),
    "number": ("เลขที่", "Number"),
    "client": ("ลูกค้า", "Client"),
    "agency": ("เอเจนซี่", "Agency"),
    "status": ("สถานะ", "Status"),
    "amount": ("จำนวนเงิน", "Amount"),
    "description": ("รายละเอียด", "Description"),
    "quantity": ("จำนวน", "Qty"),
    "unit_price": ("ราคาต่อหน่วย", "Unit price"),
    "before_vat": ("ก่อน VAT", "Before VAT"),
    "vat": ("VAT", "VAT"),
    "total": ("รวม", "Total"),
    "wht": ("หัก ณ ที่จ่าย", "Withholding"),
    "net_expected": ("ยอดรับสุทธิ", "Expected cash"),
    "balance": ("ค้างชำระ", "Balance"),
    "category": ("หมวด", "Category"),
    "vendor": ("ผู้ขาย", "Vendor"),
    "tax_id": ("เลขประจำตัวผู้เสียภาษี", "Tax ID"),
    "branch": ("สาขา", "Branch"),
    "address": ("ที่อยู่", "Address"),
    "email": ("อีเมล", "Email"),
    "phone": ("โทรศัพท์", "Phone"),
    "notes": ("หมายเหตุ", "Notes"),
    "name": ("ชื่อ", "Name"),
    "role": ("บทบาท", "Role"),
    "language": ("ภาษา", "Language"),
    "draft": ("ฉบับร่าง", "Draft"),
    "issued": ("ออกแล้ว", "Issued"),
    "paid": ("ชำระแล้ว", "Paid"),
    "overdue": ("เกินกำหนด", "Overdue"),
    "pending": ("รอ", "Pending"),
    "received": ("ได้รับแล้ว", "Received"),
    "not_required": ("ไม่ต้องมี", "Not needed"),
    "role_owner": ("เจ้าของ", "Owner"),
    "role_staff": ("พนักงาน", "Staff"),
    "role_accountant": ("นักบัญชี", "Accountant"),
    "role_viewer": ("ดูอย่างเดียว", "View only"),
    "doc_QT": ("ใบเสนอราคา", "Quotation"),
    "doc_INV": ("ใบแจ้งหนี้ / ใบวางบิล", "Invoice / Billing note"),
    "doc_RC": ("ใบเสร็จรับเงิน / ใบกำกับภาษี", "Receipt / Tax invoice"),
    "doc_RC_novat": ("ใบเสร็จรับเงิน", "Receipt"),
    "doc_CN": ("ใบลดหนี้", "Credit note"),
    "doc_DN": ("ใบเพิ่มหนี้", "Debit note"),
    "original": ("ต้นฉบับ", "Original"),
    "cat_production": ("ค่าผลิตงาน", "Production"),
    "cat_freelancer": ("ฟรีแลนซ์", "Freelancers"),
    "cat_equipment": ("อุปกรณ์", "Equipment"),
    "cat_software": ("ซอฟต์แวร์", "Software"),
    "cat_travel": ("เดินทาง", "Travel"),
    "cat_props": ("อุปกรณ์ประกอบฉาก", "Props"),
    "cat_marketing": ("การตลาด", "Marketing"),
    "cat_office": ("สำนักงาน", "Office"),
    "cat_salary": ("เงินเดือน", "Salaries"),
    "cat_professional_fees": ("ค่าวิชาชีพ / บัญชี", "Professional fees"),
    "cat_bank_fees": ("ค่าธรรมเนียมธนาคาร", "Bank fees"),
    "cat_other": ("อื่นๆ", "Other"),
    # Summary words
    "revenue": ("รายได้", "Revenue"),
    "billed": ("วางบิล", "Billed"),
    "cash_in": ("เงินเข้า", "Cash in"),
    "other_income": ("รายได้อื่น", "Other income"),
    "output_vat": ("ภาษีขาย", "Output VAT"),
    "input_vat": ("ภาษีซื้อ", "Input VAT"),
    "vat_payable": ("VAT ที่ต้องชำระ", "VAT to pay"),
    "wht_credit": ("ภาษีถูกหัก ณ ที่จ่าย (เครดิต)", "Tax withheld by clients (credit)"),
    "wht_to_remit": ("ภาษีหัก ณ ที่จ่ายที่ต้องนำส่ง", "Withholding to remit"),
    "income_tax_projected": ("ภาษีเงินได้ประมาณการทั้งปี", "Projected income tax for the year"),
    "receivables": ("ลูกหนี้ค้างชำระ", "Owed to you"),
    "days_late": ("วันเกินกำหนด", "days late"),
    "missing_50": ("50 ทวิ ที่ยังไม่ได้รับ", "50 Tawi still missing"),
    "drafts_waiting": ("เอกสารร่างรอยืนยัน", "Drafts waiting for confirmation"),
    "expenses_unreviewed": ("ค่าใช้จ่ายที่นักบัญชียังไม่ตรวจ", "Expenses not yet reviewed"),
    "vat_without_tax_invoice": ("ค่าใช้จ่ายมี VAT แต่ไม่มีใบกำกับภาษีที่ใช้ได้", "Expenses with VAT but no valid tax invoice"),
    "deadlines": ("กำหนดยื่นภาษีที่ใกล้ถึง (ยื่นออนไลน์)", "Upcoming tax deadlines (e-filing)"),
    "estimate_note": ("* ตัวเลขภาษีเป็นการประมาณการ นักบัญชีเป็นผู้ยืนยัน", "* Tax figures are estimates. The accountant confirms them."),
    "rep_owner_title": ("📊 รายงานประจำสัปดาห์ (เจ้าของ)", "📊 Weekly owner report"),
    "rep_acct_title": ("📒 รายงานสำหรับนักบัญชี", "📒 Accountant report"),
    "rep_staff_title": ("📋 งานประจำสัปดาห์", "📋 This week's to-do"),
    "rep_last_week": ("สัปดาห์ที่ผ่านมา", "Last 7 days"),
    "rep_month_to_date": ("เดือนนี้", "Month to date"),
    "rep_year_to_date": ("ตั้งแต่ต้นปี", "Year to date"),
    "last_month": ("เดือนที่แล้ว", "Last month"),
    "this_month": ("เดือนนี้", "This month"),
    "month_locked": ("✅ ปิดงวดเดือนที่แล้วแล้ว", "✅ Last month is closed"),
    "month_not_locked": ("⚠️ ยังไม่ได้ปิดงวดเดือนที่แล้ว", "⚠️ Last month is not closed yet"),
    "export_link": ("ดาวน์โหลดไฟล์ส่งนักบัญชี", "Accountant export"),
    "posting_soon": ("โพสต์ภายใน 14 วัน", "Posting in the next 14 days"),
    "to_chase_payment": ("ต้องตามเงิน", "Payments to chase"),
    "to_chase_50": ("ต้องตาม 50 ทวิ จากบริษัทเหล่านี้", "Ask these companies for their 50 Tawi"),
    # Bot replies
    "bot_unknown_user": ("ยังไม่รู้จักบัญชี LINE นี้ พิมพ์ /link ตามด้วยรหัส 6 หลักที่ได้จากเจ้าของ",
                         "I don't know this LINE account yet. Type /link and the 6-digit code from the owner."),
    "bot_linked": ("เชื่อมบัญชีแล้ว สวัสดี {name} ({role})", "Linked. Hi {name} ({role})."),
    "bot_bad_code": ("รหัสไม่ถูกต้องหรือใช้ไปแล้ว", "That code is wrong or already used."),
    "bot_no_permission": ("คุณไม่มีสิทธิ์ทำรายการนี้", "You don't have permission for that."),
    "bot_group_not_registered": ("กลุ่มนี้ยังไม่ได้ลงทะเบียน เจ้าของพิมพ์ /register jobs, accounting, summary หรือ staff",
                                 "This group isn't registered. The owner can type /register jobs, accounting, summary or staff."),
    "bot_group_registered": ("ลงทะเบียนกลุ่มนี้เป็น \"{purpose}\" แล้ว", "This group is now registered as \"{purpose}\"."),
    "bot_unknown_command": ("ไม่เข้าใจคำสั่ง พิมพ์ /help เพื่อดูคำสั่งทั้งหมด", "I didn't get that. Type /help for commands."),
    "bot_client_not_found": ("ไม่พบลูกค้า \"{q}\" เพิ่มด้วย /client ชื่อ | เลขภาษี | ที่อยู่",
                             "No client called \"{q}\". Add one with /client name | tax ID | address"),
    "bot_client_many": ("พบลูกค้าหลายราย: {names} กรุณาระบุให้ชัดขึ้น", "Several clients match: {names}. Please be more specific."),
    "bot_client_saved": ("บันทึกลูกค้า {name} แล้ว", "Saved client {name}."),
    "bot_draft_ready": ("ร่าง{doc} สำหรับ {client}\nก่อน VAT {sub}\nVAT {vat}\nรวม {total}\nหัก ณ ที่จ่าย {wht}\nรับสุทธิ {net}\n\nรอเจ้าของกดยืนยัน",
                        "Draft {doc} for {client}\nBefore VAT {sub}\nVAT {vat}\nTotal {total}\nWithholding {wht}\nExpected cash {net}\n\nWaiting for the owner to confirm."),
    "bot_issued": ("ออก{doc} เลขที่ {number} แล้ว", "Issued {doc} {number}."),
    "bot_doc_not_found": ("ไม่พบเอกสาร {q}", "Can't find document {q}."),
    "bot_payment_saved": ("บันทึกรับเงิน {cash} จาก {client} ({inv})\nหัก ณ ที่จ่าย {wht} ({rate}%)\nค้างชำระ {balance}\n{tawi}",
                          "Payment of {cash} from {client} ({inv}) recorded.\nWithholding {wht} ({rate}%)\nStill owed {balance}\n{tawi}"),
    "bot_tawi_needed": ("📌 ต้องขอ 50 ทวิ จากลูกค้ารายนี้ ระบบจะเตือนทุกสัปดาห์จนกว่าจะได้รับ",
                        "📌 We need a 50 Tawi from this client. I'll remind you weekly until it arrives."),
    "bot_receipt_drafted": ("ร่างใบเสร็จ/ใบกำกับภาษีแล้ว รอเจ้าของยืนยัน", "Receipt / tax invoice drafted, waiting for the owner."),
    "bot_tawi_marked": ("ได้รับ 50 ทวิ จาก {client} แล้ว ✅", "50 Tawi from {client} received ✅"),
    "bot_expense_saved": ("บันทึกค่าใช้จ่าย {vendor} {total} ({cat}) แล้ว", "Expense saved: {vendor} {total} ({cat})."),
    "bot_image_what": ("รูปนี้คืออะไร?", "What is this image?"),
    "bot_img_slip": ("สลิปโอนเงิน", "Transfer slip"),
    "bot_img_receipt": ("ใบเสร็จค่าใช้จ่าย", "Expense receipt"),
    "bot_img_tawi": ("50 ทวิ", "50 Tawi"),
    "bot_img_ignore": ("ไม่ต้องบันทึก", "Ignore"),
    "bot_slip_which": ("สลิปนี้ของใบแจ้งหนี้ไหน? พิมพ์ /paid เลขที่ จำนวนเงิน", "Which invoice is this slip for? Type /paid number amount"),
    "bot_receipt_how": ("พิมพ์ /expense จำนวนเงิน ผู้ขาย [หมวด] [vat] เพื่อบันทึก รูปจะถูกแนบให้อัตโนมัติ",
                        "Type /expense amount vendor [category] [vat] to save it. The photo will be attached."),
    "bot_tawi_which": ("50 ทวิ นี้ของบริษัทไหน?", "Which company is this 50 Tawi from?"),
    "bot_ignored": ("โอเค ไม่บันทึก", "OK, not saved."),
    "bot_lang_set": ("ตั้งภาษาเป็นไทยแล้ว", "Language set to English."),
    "bot_nothing": ("ไม่มีรายการ", "Nothing here."),
    "bot_owner_only_here": ("ข้อมูลนี้ดูได้ในแชทส่วนตัวกับบอทเท่านั้น", "That's only shown in your private chat with the bot."),
    "bot_login_link": ("ลิงก์เข้าสู่ระบบ (ใช้ได้ 15 นาที):\n{url}", "Your login link (valid 15 minutes):\n{url}"),
    "bot_month_locked": ("เดือนนี้ปิดงวดแล้ว แก้ไขไม่ได้ ใช้ใบลดหนี้/ใบเพิ่มหนี้แทน",
                         "That month is closed. Use a credit or debit note instead."),
    "bot_error": ("ทำรายการไม่สำเร็จ: {err}", "Couldn't do that: {err}"),
    "bot_confirm_btn": ("ยืนยันออกเอกสาร", "Confirm and issue"),
    "bot_discard_btn": ("ลบร่าง", "Discard draft"),
    "bot_discarded": ("ลบร่างแล้ว", "Draft discarded."),
    "bot_ai_off": ("ยังไม่ได้เปิดใช้ AI ใช้คำสั่ง /help แทน", "The AI add-on is off. Use /help commands instead."),
    "bot_open_invoices": ("ใบแจ้งหนี้ค้างชำระ", "Unpaid invoices"),
    "cash_this_month": ("💰 รับเงินแล้วเดือนนี้", "💰 Received this month"),
    "still_expected_this_month": ("⏳ ยังรอรับเดือนนี้", "⏳ Still expected this month"),
    "bot_schedule_set": ("ตั้งงวดชำระ {inv} แล้ว:\n{rows}", "Payment schedule for {inv} saved:\n{rows}"),
    "schedule_total_mismatch": ("ยอดแต่ละงวดรวมกันไม่เท่ากับยอดใบแจ้งหนี้", "The instalments don't add up to the invoice total"),
    "schedule_needs_dates": ("ต้องใส่วันครบกำหนดทุกงวด", "Every instalment needs a due date"),
    "bot_img_personal": ("ใบเสร็จส่วนตัว", "Personal receipt"),
    "bot_receipt_stored": ("เก็บใบเสร็จเข้ากล่องใบเสร็จแล้ว (#{n}) พิมพ์ /expense จำนวนเงิน ผู้ขาย เพื่อบันทึก หรือให้นักบัญชีบันทึกจากเว็บ",
                           "Receipt saved to the inbox (#{n}). Type /expense amount vendor to log it now, or log it later in the app."),
    "bot_receipt_personal": ("เก็บเป็นใบเสร็จส่วนตัวแล้ว (ไม่ปนกับบัญชีบริษัท)", "Saved as a personal receipt (kept out of the company books)."),
    "err_client_tax_id": ("ใบกำกับภาษีต้องมีเลขประจำตัวผู้เสียภาษีและสาขาของลูกค้า เพิ่มด้วย /client ชื่อ | เลขภาษี",
                          "A tax invoice needs the client's tax ID and branch. Add it with /client name | tax ID"),
    "err_vat_started": ("ตอนนี้จดทะเบียน VAT แล้ว แต่ใบแจ้งหนี้นี้ยังไม่มี VAT ให้ยกเลิกและออกใบแจ้งหนี้ใหม่ที่มี VAT",
                        "VAT now applies but this invoice has no VAT. Void it and issue a new invoice with VAT."),
    "err_draft_receipts": ("ยังมีใบเสร็จ/ใบกำกับภาษีฉบับร่างในเดือนนี้ ต้องออกก่อนปิดงวด",
                           "There are draft receipts / tax invoices in this month. Issue them before closing."),
    "draft_receipts": ("ใบเสร็จ/ใบกำกับภาษีที่ยังเป็นร่าง", "Receipts / tax invoices still in draft"),
    "receipt_inbox": ("กล่องใบเสร็จ", "Receipt inbox"),
    "open_app": ("เปิดแอป", "Open the app"),
    "personal": ("บัญชีส่วนตัว", "Personal"),
    "balance_left": ("คงเหลือ", "Left over"),
    "pcat_salary_from_company": ("เงินเดือนจากบริษัท", "Salary from company"),
    "pcat_dividend": ("เงินปันผล", "Dividends"),
    "pcat_personal_brand": ("รายได้ส่วนตัว", "Personal brand income"),
    "pcat_investment": ("ผลตอบแทนการลงทุน", "Investment returns"),
    "pcat_other_income": ("รายได้อื่น", "Other income"),
    "pcat_food": ("อาหาร", "Food"),
    "pcat_home": ("บ้าน/ที่พัก", "Home"),
    "pcat_transport": ("เดินทาง", "Transport"),
    "pcat_shopping": ("ช้อปปิ้ง", "Shopping"),
    "pcat_health": ("สุขภาพ", "Health"),
    "pcat_insurance": ("ประกัน", "Insurance"),
    "pcat_family": ("ครอบครัว", "Family"),
    "pcat_travel": ("ท่องเที่ยว", "Travel"),
    "pcat_tax": ("ภาษี", "Tax"),
    "pcat_savings": ("ออม/ลงทุน", "Savings & investing"),
    "pcat_other_expense": ("อื่นๆ", "Other"),
    # --- AI add-on and scheduler (appended)
    "ai_slip_seen": ("จินนี่เห็นสลิปโอนเงิน {amount} บาท จาก {who} — ตรงกับใบแจ้งหนี้ไหน?", "Jinny sees a transfer slip of {amount} THB from {who} — which invoice is it for?"),
    "ai_receipt_seen": ("ใบเสร็จจาก {vendor} ยอด {amount} (VAT {vat}) วันที่ {date} เก็บในกล่องใบเสร็จ #{n} แล้ว บันทึกเป็นค่าใช้จ่ายเลยไหม?", "Receipt from {vendor}, {amount} (VAT {vat}) dated {date}, stored in inbox #{n}. Save it as an expense?"),
    "ai_save_expense_btn": ("บันทึกค่าใช้จ่าย", "Save expense"),
    "ai_keep_inbox_btn": ("เก็บไว้ก่อน", "Keep in inbox"),
    "ai_tawi_seen": ("จินนี่เห็น 50 ทวิ จาก {who} — ของรายการไหน?", "Jinny sees a 50 Tawi from {who} — which payment is it for?"),
    "ai_expense_saved": ("บันทึกค่าใช้จ่าย {vendor} {total} บาทแล้ว", "Expense saved: {vendor} {total} THB"),
    "ai_expense_already": ("ใบเสร็จนี้บันทึกเป็นค่าใช้จ่ายแล้ว", "This receipt is already saved as an expense"),
    "ai_insight_title": ("ข้อสังเกตจากจินนี่ (AI)", "Jinny's insights (AI)"),
    "sched_tawi_title": ("50 ทวิ ที่ยังไม่ได้รับ — กรุณาติดตามกับลูกค้า", "50 Tawi still missing — please follow up with these clients"),
    "sched_ewht_title": ("ลูกค้าที่ใช้ e-Withholding — กรุณาตรวจสอบในระบบกรมสรรพากร", "e-Withholding clients — please check the RD e-Withholding record"),
    "sched_overdue_title": ("ใบแจ้งหนี้เกินกำหนดชำระ", "Overdue invoices"),
    "sched_drafts_waiting": ("มีเอกสารร่างรอยืนยัน {n} ฉบับ (เกิน 1 วัน)", "{n} draft documents waiting for your confirmation (over 1 day)"),
    "sched_recurring_title": ("ร่างใบแจ้งหนี้รายเดือน", "Monthly recurring invoice draft"),
    "sched_deadline": ("อีก {days} วันครบกำหนดยื่น {form} ({label}) งวด {period} — ยื่นออนไลน์ภายใน {due}", "{days} days until {form} ({label}) for {period} is due — e-file by {due}"),
    "sched_digest_title": ("สรุปประจำสัปดาห์", "Weekly digest"),
}

HELP = {
    "th": """คำสั่ง (ในกลุ่มพิมพ์ / นำหน้า หรือแท็กบอท)
/quote ลูกค้า | รายละเอียด | จำนวนเงิน  — ร่างใบเสนอราคา
/invoice ลูกค้า | รายละเอียด | จำนวนเงิน — ร่างใบแจ้งหนี้
/invoice ลูกค้า | รายละเอียด | จำนวนเงิน | หัก% | 50% 15/01/2027, 50% 28/02/2027 — ใบแจ้งหนี้แบบแบ่งงวด
/schedule เลขใบแจ้งหนี้ 30% now, 70% 31/03/2027 — ตั้งมัดจำ/งวดชำระ
/month — เงินเข้าเดือนนี้ และยอดที่ยังรอรับ
/paid เลขใบแจ้งหนี้ เงินที่ได้รับ [หัก%] — บันทึกรับเงิน
/got50 เลขใบแจ้งหนี้ หรือ ชื่อลูกค้า — ได้รับ 50 ทวิ แล้ว
/missing50 — รายชื่อบริษัทที่ยังไม่ส่ง 50 ทวิ
/ask50 เลขใบแจ้งหนี้ — ข้อความขอ 50 ทวิ ส่งให้ลูกค้า
/expense จำนวนเงิน ผู้ขาย [หมวด] [vat] — บันทึกค่าใช้จ่าย
/owed — ใครยังค้างจ่าย
/client ชื่อ | เลขภาษี | ที่อยู่ | อีเมล — เพิ่มลูกค้า
/job ลูกค้า | งาน | วันโพสต์ | ค่าจ้าง — เพิ่มงาน
/convert เลขใบเสนอราคา — ทำใบแจ้งหนี้จากใบเสนอราคา
/inbox — กล่องใบเสร็จ
/me 250 อาหาร  หรือ  /me +50000 เงินเดือน — บัญชีส่วนตัว (เจ้าของ, แชทส่วนตัว)
/drafts — เอกสารที่รอยืนยัน
/summary — สรุปเดือนนี้ (เจ้าของ/นักบัญชี)
/vat — VAT เดือนนี้ (เจ้าของ/นักบัญชี)
/report — รายงานประจำสัปดาห์ของคุณ
/login — ลิงก์เข้าเว็บ
/lang en — เปลี่ยนเป็นภาษาอังกฤษ
ส่งรูปสลิป ใบเสร็จ หรือ 50 ทวิ ได้เลย""",
    "en": """Commands (in groups, start with / or tag the bot)
/quote client | description | amount — draft a quotation
/invoice client | description | amount — draft an invoice
/invoice client | description | amount | wht% | 50% 15/01/2027, 50% 28/02/2027 — invoice with a deposit schedule
/schedule invoice-no 30% now, 70% 31/03/2027 — set deposit / instalments
/month — money received this month and what's still expected
/paid invoice-no cash-received [wht%] — record a payment
/got50 invoice-no or client — 50 Tawi received
/missing50 — companies that still owe a 50 Tawi
/ask50 invoice-no — message asking the client for the 50 Tawi
/expense amount vendor [category] [vat] — log an expense
/owed — who still owes money
/client name | tax ID | address | email — add a client
/job client | title | posting date | fee — add a job
/convert quote-no — turn a quotation into an invoice
/inbox — receipt inbox
/me 250 food  or  /me +50000 salary — personal book (owner, private chat)
/drafts — documents waiting for confirmation
/summary — this month (owner/accountant)
/vat — VAT this month (owner/accountant)
/report — your weekly report now
/login — dashboard login link
/lang th — switch to Thai
You can also just send a photo of a slip, receipt or 50 Tawi.""",
}


def t(key: str, lang: str = "th", **kwargs) -> str:
    pair = STRINGS.get(key)
    if pair is None:
        text = key
    else:
        text = pair[0] if lang == "th" else pair[1]
    return text.format(**kwargs) if kwargs else text
