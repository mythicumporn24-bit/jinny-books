#!/bin/bash
# Run Jinny Books on a Mac and expose it to LINE through a free ngrok address.
# Usage:  ./scripts/mac-start.sh            (from the repo folder)
# Needs:  Python 3.12+, `brew install pango ngrok`, and a .env file (copy .env.example).
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  echo "No .env file. Copy .env.example to .env and fill it in first." >&2
  exit 1
fi
set -a; source .env; set +a

export DATABASE_URL="${DATABASE_URL:-sqlite:///$HOME/JinnyBooks/books.db}"
export FILES_DIR="${FILES_DIR:-$HOME/JinnyBooks/files}"
mkdir -p "$FILES_DIR"

if [ ! -d .venv ]; then
  PY="$(command -v python3.12 || command -v python3.13 || command -v python3)"
  "$PY" -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi

# WeasyPrint finds Homebrew's pango through this path on Apple Silicon
export DYLD_FALLBACK_LIBRARY_PATH="${DYLD_FALLBACK_LIBRARY_PATH:-/opt/homebrew/lib}"

# Keep the Mac awake while the app runs (lid open or on power)
caffeinate -dimsu -w $$ &

if [ -n "${NGROK_DOMAIN:-}" ]; then
  ngrok http --url="$NGROK_DOMAIN" 8000 --log=stdout > "$HOME/JinnyBooks/ngrok.log" 2>&1 &
  NGROK_PID=$!
  trap 'kill $NGROK_PID 2>/dev/null || true' EXIT
  echo "Public address: https://$NGROK_DOMAIN  (LINE webhook: https://$NGROK_DOMAIN/webhooks/line)"
fi

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips='*'
