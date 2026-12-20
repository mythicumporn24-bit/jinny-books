# Messaging apps for Jinny (จินนี่)

Jinny works the same in every app. The chat code (`app/bot.py`) is shared; each app has a small adapter in
`app/channels/`. When an app is not configured, its adapter just stores outgoing messages in memory
(`OUTBOX`) and nothing is sent, so you can turn apps on one at a time.

Set `BASE_URL` to your public HTTPS address (for example `https://books.example.com`). Each person links their
account by sending their link code to the bot (`link 123456`) from the owner's Settings → People page.

## LINE (built in)
1. Create a LINE Official Account and enable Messaging API at <https://developers.line.biz/console/>.
2. Env: `LINE_CHANNEL_SECRET`, `LINE_CHANNEL_ACCESS_TOKEN`.
3. Webhook URL: `{BASE_URL}/webhooks/line`. Turn on "Allow bot to join group chats".

## Telegram
1. In Telegram, message **@BotFather** → `/newbot` → copy the token. For groups run `/setprivacy` → *Disable*
   if you want Jinny to see photos sent in the group (text still needs `@botname` or a `/command`).
2. Env: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME` (without @), `TELEGRAM_WEBHOOK_SECRET` (any random string).
3. Register the webhook once:
   ```
   curl "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
     -d url="$BASE_URL/webhooks/telegram" -d secret_token="$TELEGRAM_WEBHOOK_SECRET" \
     -d allowed_updates='["message","callback_query","my_chat_member"]'
   ```
- In a group Jinny answers only when the message starts with `/` or mentions `@botname`. In a private chat every message is for Jinny.

## Discord
Uses Discord's *Interactions endpoint* (HTTPS only, no always-on gateway connection).
1. <https://discord.com/developers/applications> → New Application → copy **Application ID** and **Public Key**;
   Bot tab → Reset Token → copy **Bot token**.
2. Env: `DISCORD_APPLICATION_ID`, `DISCORD_PUBLIC_KEY`, `DISCORD_BOT_TOKEN`.
3. General Information → *Interactions Endpoint URL*: `{BASE_URL}/webhooks/discord` (Discord sends a signed PING to check it).
4. Register the slash command once: `python -m app.channels.discord register`.
5. Invite the bot (OAuth2 → URL Generator → scopes `bot` + `applications.commands`, permission *Send Messages*).
- Use `/jinny text:summary` or `/jinny file:<photo of receipt>`. Buttons work in servers and DMs.
- Limitation: without a gateway connection Jinny cannot read normal (non-slash) messages or photos posted
  in a channel; staff must use `/jinny file:`.

## WhatsApp (Meta Cloud API)
1. <https://developers.facebook.com/> → Create app → *Business* → add **WhatsApp**. You need a Meta Business
   account and a phone number that is not already on the WhatsApp app.
2. Env: `WHATSAPP_TOKEN` (permanent System User token), `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`
   (App settings → Basic), `WHATSAPP_VERIFY_TOKEN` (any random string).
3. WhatsApp → Configuration → Callback URL `{BASE_URL}/webhooks/whatsapp`, verify token as above, subscribe to `messages`.
- 1:1 chats only (the Cloud API has no group chats). Scheduled reminders sent more than 24 h after the
  person's last message need an approved *template* — free-form pushes outside that window will be rejected by Meta.

## Email
- Outgoing (reports, reminders): `SMTP_HOST`, `SMTP_PORT` (587 STARTTLS or 465 SSL), `SMTP_USER`, `SMTP_PASSWORD`,
  `SMTP_FROM`. Gmail / Google Workspace: use an *App password*.
- Incoming (forward invoices/receipts to the bot): `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD` (optional `IMAP_PORT`, default 993).
  The scheduler should call `app.channels.email.poll_inbox(db)` every few minutes. Only mail from an address that matches a
  person's email in Settings is accepted; attachments (photos/PDF) go to the receipt inbox, the subject line is read as a command.

## Which app should the team use?
For a Thai team **LINE** is the most familiar, but a LINE Official Account is no longer really "free": the free
plan includes only a small monthly quota of push messages (scheduled reports and reminders count against it) and
paid packages are needed beyond that; LINE Thailand has also announced charges for Reply-API messages above
25,000/month from February 2027 ([LINE pricing](https://developers.line.biz/en/docs/messaging-api/pricing/),
[Thai package prices](https://www.relevantaudience.com/social-media-marketing/line-oa-pricing-thailand/),
[Reply API change](https://www.relevantaudience.com/social-media-marketing/line-reply-api-25000-free-messages-agency-global-platform/)).
Setting up a LINE dev account itself is free and takes ~15 minutes. **Telegram** is completely free, has no message
quota, supports groups and photo uploads, and is the easiest to set up (one chat with @BotFather) — the best
"free and easy" choice. **Discord** is also free and good for a desk-based team, but Jinny is driven by
`/jinny` slash commands, which is less natural on a phone. **WhatsApp** needs a Meta Business account, has no
groups in the API, and charges per template message (business-initiated reminders/reports) under Meta's
per-message pricing ([Meta pricing](https://developers.facebook.com/docs/whatsapp/pricing)) — use it only if a
person refuses other apps. **Email** is free and universal and ideal for the accountant (monthly packs, PDFs)
and as the fallback for any report. Recommended setup: LINE (or Telegram) for staff, email for the accountant,
and any app the owner prefers for the weekly master report — `User.preferred_channel` chooses per person.
