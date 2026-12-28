#!/usr/bin/env bash
# Runs before the app starts: database present and consistent, migrations known.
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
DATA_DIR="${AZD_DATA_DIR:-$PWD/data}"
mkdir -p "$DATA_DIR"

if [[ -z "${DATABASE_URL:-}" ]]; then
  db="${AZD_DB_PATH:-$DATA_DIR/azadrah.db}"
  if [[ -f "$db" ]]; then
    python - "$db" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
result = con.execute("PRAGMA integrity_check").fetchone()[0]
if result != "ok":
    raise SystemExit(f"FATAL: database integrity check failed: {result}")
print("preflight: sqlite integrity ok")
PY
  else
    echo "preflight: no database yet — it will be created and seeded"
  fi
  python - <<'PY'
from app.db import init_db
init_db()          # create/alter the schema, then verify it opens
print("preflight: schema up to date")
PY
else
  python - <<'PY'
import os, sys
from sqlalchemy import create_engine, text
url = os.environ["DATABASE_URL"]
try:
    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 10})
    with engine.connect() as c:
        c.execute(text("SELECT 1"))
    print("preflight: postgres reachable")
except Exception as exc:
    print(f"FATAL: cannot reach database: {type(exc).__name__}: {exc}", file=sys.stderr)
    raise SystemExit(1)
PY
fi
echo "preflight: ok"
