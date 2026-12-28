#!/usr/bin/env bash
# Restore a SQLite backup. Refuses to overwrite a live database unless forced,
# and verifies the backup's integrity *before* touching anything.
#   usage: deploy/restore.sh /path/to/nexus-20261227T120000Z.db.gz [--force]
set -euo pipefail
src="${1:?usage: restore.sh <backup.db.gz|backup.dump> [--force]}"
force="${2:-}"
DATA_DIR="${AZD_DATA_DIR:-$(cd "$(dirname "$0")/.." && pwd)/data}"
db="${AZD_DB_PATH:-$DATA_DIR/azadrah.db}"

if [[ "$src" == *.dump ]]; then
  echo "Postgres dump detected: pg_restore --clean --no-owner -d \"\$DATABASE_URL\" $src"
  exit 0
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
gzip -dc "$src" > "$tmp/restore.db"
python - "$tmp/restore.db" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
bad = con.execute("PRAGMA integrity_check").fetchone()[0]
if bad != "ok":
    raise SystemExit(f"backup is corrupt: {bad}")
print("backup integrity ok")
PY

if [[ -f "$db" && "$force" != "--force" ]]; then
  echo "refusing to overwrite $db (stop the service and pass --force)" >&2
  exit 2
fi
[[ -f "$db" ]] && cp -a "$db" "$db.pre-restore.$(date -u +%s)" && echo "old database preserved"
mv "$tmp/restore.db" "$db"
rm -f "$db-wal" "$db-shm"
echo "restored $db — start the service and check /api/health"
