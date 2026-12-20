# Deploying NoonBooks (step by step, no coding needed)

You need: a GitHub account (the code lives there), a hosting account (Render is easiest), and a
LINE Official Account (free). Allow about one hour.

## 1. Host the app on Render

1. Sign in at <https://render.com> with GitHub.
2. Click **New + → Blueprint**, choose this repository. Render reads `render.yaml` and creates a
   web service with a **persistent disk** mounted at `/data` (the database and all files live there).
   Persistent disks need a paid instance (Starter plan) — the free plan wipes your data on restart.
3. When asked, fill in:
   - `BASE_URL` — optional on Render (it is filled in automatically from the address Render gives you)
   - `LINE_CHANNEL_SECRET`, `LINE_CHANNEL_ACCESS_TOKEN` — from step 2 below (you can add them later)
   - `ANTHROPIC_API_KEY` — optional; leave blank for the rules-only bot
4. `SECRET_KEY` and `OWNER_SETUP_TOKEN` are generated for you. Find them under **Environment**.
5. Wait for the deploy to finish; `https://<your-host>/healthz` should show `{"ok": true}`.

**Using Postgres instead of a disk:** create a Render PostgreSQL database and set `DATABASE_URL` to its
connection string. Uploaded files still need a disk (`FILES_DIR=/data/files`).

**Fly.io:** `fly launch --no-deploy`, `fly volumes create data --size 3 --region sin`,
`fly secrets set SECRET_KEY=... OWNER_SETUP_TOKEN=... BASE_URL=https://<app>.fly.dev LINE_CHANNEL_SECRET=... LINE_CHANNEL_ACCESS_TOKEN=...`,
then `fly deploy` (uses `fly.toml`). **Railway:** new project from repo (Dockerfile), add a volume at
`/data`, set the same variables.

All variables are listed with comments in [`.env.example`](../.env.example).

## 2. Create the LINE bot (free)

1. Go to <https://developers.line.biz/console/> and log in with your LINE account.
2. **Create a provider** (e.g. your company name).
3. In the provider, **Create a new channel → Messaging API**. Fill in name ("Jinny / จินนี่"), category,
   and agree to terms. (Since 2024 LINE may ask you to create a LINE Official Account first via
   LINE Official Account Manager and then enable Messaging API for it — follow the on-screen link.)
4. **Basic settings tab** → copy **Channel secret** → put it in `LINE_CHANNEL_SECRET`.
5. **Messaging API tab** → **Channel access token (long-lived)** → **Issue** → copy into
   `LINE_CHANNEL_ACCESS_TOKEN`. Redeploy/restart the app after setting both.
6. Still on the Messaging API tab:
   - **Webhook URL**: `https://<your-host>/webhooks/line` → **Update** → **Verify** (should say Success)
   - Turn **Use webhook** ON
   - **Allow bot to join group chats**: Enabled (click Edit; it opens LINE Official Account Manager)
   - **Auto-reply messages**: Disabled, **Greeting messages**: optional
7. Scan the bot's QR code (Messaging API tab) with your phone to add Jinny as a friend.

The free LINE plan includes a monthly quota of push messages (replies to a message are free). Weekly
reports use pushes; for a 3–4 person team the free quota is normally enough.

Other chat apps (optional): Telegram (`/webhooks/telegram`), Discord (`/webhooks/discord`),
WhatsApp Cloud API (`/webhooks/whatsapp`) and email — fill the matching variables in `.env.example`.

## 3. First run

1. Open `https://<your-host>/setup/<OWNER_SETUP_TOKEN>` and create the owner account. Then fill in the
   company settings (Thai/English name, tax ID, branch, address, VAT start date, PromptPay, logo, stamp).
2. In **Users**, add the staff member and the accountant. Each gets a 6-digit link code. A 4th seat can be
   added later.
3. Each person opens a private chat with Jinny in LINE and types `/link 123456` (their own code).

## 4. Group chats

Create the LINE groups, invite Jinny, and in each group the **owner** types:

| Group | Command | What happens there |
|---|---|---|
| Jobs (owner + staff) | `/register jobs` | invoices, slips, 50 ทวิ, receipts |
| Accounting (owner + accountant) | `/register accounting` | accountant reports, VAT, month close |
| Summary (owner only) | `/register summary` | weekly master report |
| Staff (staff + Jinny) | `/register staff` | the employee's own chat to send invoices/receipts |

In groups Jinny only reacts when tagged (`@Jinny ...`), called by name (`จินนี่ ...`) or given a `/command`.

## 5. Backups

- SQLite: download `/data/books.db` and `/data/files` regularly (Render shell or `fly ssh sftp`), or use
  the Excel export from the app every month and keep it with the accountant.
- Postgres: enable the host's daily backups.
- Thai law requires keeping accounting records and tax documents for **at least 5 years** (up to 7 if
  the RD extends it) — keep backups at least that long.

## 6. Updating

Push to GitHub → CI runs tests → merge to `main` → Render/Fly redeploys automatically.
