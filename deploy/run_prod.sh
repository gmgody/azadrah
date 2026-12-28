#!/usr/bin/env bash
# Production launcher: one worker (single-owner scheduler), proxy headers from
# a trusted peer only, graceful shutdown on SIGTERM, no server banner.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -f .env ]]; then
  # load .env without overriding variables the caller/service manager already set
  while IFS='=' read -r key value; do
    [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    [[ -n "${!key+x}" ]] && continue
    export "$key=$value"
  done < .env
fi

: "${PORT:=8000}"
: "${AZD_TRUSTED_PROXIES:=127.0.0.1}"
export AZD_ENV="${AZD_ENV:-production}"

if [[ -z "${AZD_SECRET_KEY:-}" ]]; then
  echo "WARN: AZD_SECRET_KEY is empty — a key will be generated into \$AZD_DATA_DIR/secret.key." >&2
fi
if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "NOTE: no DATABASE_URL — using SQLite at \$AZD_DATA_DIR. This requires a" >&2
  echo "      persistent filesystem. On Render/Fly free tiers use Postgres or a volume." >&2
fi

exec python -m uvicorn app.main:app \
  --host 0.0.0.0 --port "$PORT" \
  --proxy-headers --forwarded-allow-ips "$AZD_TRUSTED_PROXIES" \
  --workers 1 \
  --no-server-header \
  --timeout-graceful-shutdown 25 \
  --timeout-keep-alive 30 \
  --log-level "$(printf %s "${AZD_LOG_LEVEL:-info}" | tr "[:upper:]" "[:lower:]")" \
  --access-log
