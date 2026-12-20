# Run Jinny Books for free on a Mac

Free, no credit card. The trade-off: Jinny only answers while the Mac is **on and awake**, and the
Monday 9:00 reports only go out if the Mac is awake then. Your data stays on the Mac, so keep the
daily backup on.

## 1. Install the tools (once)

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"   # if you don't have Homebrew
brew install python@3.12 pango ngrok
git clone https://github.com/mythicumporn24-bit/jinny-books ~/jinny-books
cd ~/jinny-books && cp .env.example .env
```

## 2. Get a free web address from ngrok

1. Sign up free at ngrok.com (no card).
2. In the ngrok dashboard copy your **authtoken**, then run `ngrok config add-authtoken <token>`.
3. Under **Domains** you get one free fixed address like `something.ngrok-free.app`.
   Put it in `.env` as `NGROK_DOMAIN=something.ngrok-free.app` and `BASE_URL=https://something.ngrok-free.app`.

## 3. Fill in `.env`

- `SECRET_KEY` and `OWNER_SETUP_TOKEN`: any long random text (run `openssl rand -hex 24` twice).
- `LINE_CHANNEL_SECRET`, `LINE_CHANNEL_ACCESS_TOKEN`: from developers.line.biz (see DEPLOY.md, "LINE").
- Leave `ANTHROPIC_API_KEY` empty unless you want smart mode (it costs per use).

## 4. Start it

```bash
./scripts/mac-start.sh
```

Then:
- Open `https://<your ngrok address>/setup/<OWNER_SETUP_TOKEN>` and enter the company details.
- In the LINE Developers console set the webhook URL to `https://<your ngrok address>/webhooks/line`,
  press **Verify**, and turn **Use webhook** on.

## 5. Start automatically when you log in (optional)

```bash
sed "s#REPO_PATH#$HOME/jinny-books#" scripts/com.jinnybooks.plist > ~/Library/LaunchAgents/com.jinnybooks.plist
launchctl load ~/Library/LaunchAgents/com.jinnybooks.plist
```

In **System Settings → Energy** (or Battery → Options) turn on "Prevent automatic sleeping when the
display is off" while on power, so the bot keeps answering.

## 6. Backups

The data is in `~/JinnyBooks/` (the database file and the receipts folder). Turn on Time Machine, or
run `.venv/bin/python -m app.cli backup` to make a zip in `data/backups/`. Copy those zips to
iCloud Drive or Google Drive.

## Moving to a cloud server later

Copy `~/JinnyBooks/books.db` and `~/JinnyBooks/files/` to the server's `/data/`, set the same `.env`
values there, and change the LINE webhook URL to the new address.
