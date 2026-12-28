#!/usr/bin/env python3
"""Copy every row of the local SQLite database into Postgres.

Used once when the shop moves from the ephemeral disk to a real database, so the
users, orders, delivered configs and unused codes survive the move.

    DATABASE_URL=postgresql://… python deploy/migrate_to_postgres.py --source data/azadrah.db
"""
from __future__ import annotations

import argparse
import pathlib
import sys

from sqlalchemy import create_engine, select

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app import models as _models            # noqa: E402,F401  (registers the models)
assert _models is not None
from app.db import Base                     # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default="data/azadrah.db")
    parser.add_argument("--target", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    target_url = args.target or __import__("os").getenv("DATABASE_URL", "")
    if not target_url:
        raise SystemExit("DATABASE_URL (or --target) is required")
    if target_url.startswith("sqlite") and args.source in target_url:
        raise SystemExit("source and target are the same database")

    source_path = pathlib.Path(args.source)
    if not source_path.exists():
        raise SystemExit(f"source database not found: {source_path}")

    src = create_engine(f"sqlite:///{source_path}", future=True)
    dst = create_engine(target_url, future=True)
    import app.db as app_db
    app_db._url, app_db.engine = target_url, dst   # point the ORM at the target
    Base.metadata.create_all(dst)

    total = 0
    skipped: list[str] = []
    for table in Base.metadata.sorted_tables:
        rows = [dict(row._mapping) for row in src.connect().execute(select(table))]
        if not rows:
            print(f"{table.name}: empty")
            continue
        if args.dry_run:
            print(f"{table.name}: would copy {len(rows)} rows")
            continue
        with dst.begin() as conn:
            for row in rows:
                try:
                    conn.execute(table.insert(), [row])
                except Exception as exc:            # noqa: BLE001 - report, keep going
                    reason = str(exc).splitlines()[0][:90]
                    skipped.append(f"{table.name}: {reason}")
                    print(f"{table.name}: row skipped — {reason}")
        total += len(rows)
        print(f"{table.name}: {len(rows)} rows")
    print(f"done — {total} rows copied")
    if skipped:
        print(f"{len(skipped)} row(s) skipped (usually rows whose user/order was "
              f"already deleted):")
        for line in skipped[:10]:
            print("  •", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
