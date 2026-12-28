#!/usr/bin/env bash
# آزادراه backup: consistent snapshot + integrity verification + rotation.
#   SQLite   -> online ".backup" (safe while the app is running), gzip, verify
#   Postgres -> pg_dump -Fc
# Exit code is non-zero if the snapshot cannot be verified — a cron job that
# silently produces corrupt backups is worse than no backup.
set -euo pipefail

DATA_DIR="${AZD_DATA_DIR:-$(cd "$(dirname "$0")/.." && pwd)/data}"
BACKUP_DIR="${AZD_BACKUP_DIR:-$DATA_DIR/backups}"
KEEP="${AZD_BACKUP_KEEP:-14}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUP_DIR"

if [[ -n "${DATABASE_URL:-}" && "${DATABASE_URL}" == postgresql* ]]; then
  command -v pg_dump >/dev/null || { echo "pg_dump not installed" >&2; exit 1; }
  target="$BACKUP_DIR/nexus-$STAMP.dump"
  pg_dump "$DATABASE_URL" --no-owner --no-privileges -Fc -f "$target"
  out="$target"
else
  db="${AZD_DB_PATH:-$DATA_DIR/azadrah.db}"
  [[ -f "$db" ]] || { echo "database not found: $db" >&2; exit 2; }
  tmp="$BACKUP_DIR/.snapshot-$STAMP.db"
  python - "$db" "$tmp" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
with sqlite3.connect(src) as s, sqlite3.connect(dst) as d:
    s.backup(d)                      # consistent online snapshot, WAL included
    rows = d.execute("PRAGMA integrity_check").fetchone()[0]
    if rows != "ok":
        raise SystemExit(f"integrity_check failed on the snapshot: {rows}")
PY
  out="$BACKUP_DIR/nexus-$STAMP.db.gz"
  gzip -c "$tmp" > "$out"
  rm -f "$tmp"
  # prove the compressed copy is readable and intact, not just written
  gzip -t "$out"
  python - "$out" <<'PY'
import gzip, sqlite3, sys, tempfile, os
with gzip.open(sys.argv[1]) as f, tempfile.NamedTemporaryFile(suffix=".db", delete=False) as t:
    t.write(f.read()); path = t.name
try:
    con = sqlite3.connect(path)
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    tables = con.execute("select count(*) from sqlite_master where type='table'").fetchone()[0]
    print(f"verified: integrity ok, {tables} tables")
finally:
    os.unlink(path)
PY
fi

size=$(du -h "$out" | cut -f1)
echo "backup ok -> $out ($size)"
ls -1t "$BACKUP_DIR"/nexus-* 2>/dev/null | tail -n "+$((KEEP + 1))" | while read -r old; do
  echo "prune: $old"; rm -f "$old"
done
