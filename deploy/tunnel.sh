#!/usr/bin/env bash
# Demo-only public endpoint: a Cloudflare quick tunnel in front of the local app.
# Quick tunnels carry no uptime guarantee; this supervisor only re-establishes the
# connection when the connector dies, and records the current URL in
# data/public-url.txt so other tooling can pick it up.
#   usage: deploy/tunnel.sh [port]
set -uo pipefail
PORT="${1:-8000}"
cd "$(dirname "$0")/.."
URL_FILE="data/public-url.txt"
mkdir -p data

if [[ ! -x /tmp/cloudflared ]]; then
  curl -fsSL -o /tmp/cloudflared \
    https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
  chmod +x /tmp/cloudflared
fi

while true; do
  # http2 over TCP re-registers far more reliably than QUIC on restricted egress
  /tmp/cloudflared tunnel --url "http://127.0.0.1:${PORT}" \
      --protocol http2 --retries 10 --grace-period 30s \
      --no-autoupdate --loglevel info 2>&1 | while IFS= read -r line; do
    printf '%s\n' "$line"
    url=$(printf '%s' "$line" | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | head -1 || true)
    if [[ -n "$url" ]]; then
      printf '%s\n' "$url" > "$URL_FILE"
      printf 'PUBLIC_URL=%s\n' "$url"
    fi
  done
  echo "cloudflared exited; restarting in 3s" >&2
  sleep 3
done
