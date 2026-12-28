"""Forward-only schema updates.

`create_all` creates missing tables but never alters existing ones, so a running
deployment that gains a column would break at the first query. This adds any
column that exists in the model but not in the database, using a nullable
`ALTER TABLE ... ADD COLUMN` (the SQLite-safe form). It is idempotent and runs
before the app accepts traffic (see preflight + lifespan).
"""
from __future__ import annotations

import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from .db import Base

log = logging.getLogger("azadrah.migrations")

_TYPE_SQL = {
    "INTEGER": "INTEGER", "BIGINT": "INTEGER", "SMALLINT": "INTEGER",
    "VARCHAR": "VARCHAR", "TEXT": "TEXT", "BOOLEAN": "BOOLEAN",
    "DATETIME": "DATETIME", "DATE": "DATE", "FLOAT": "FLOAT",
    "NUMERIC": "NUMERIC", "DECIMAL": "NUMERIC",
}


def _sql_type(column, dialect) -> str:             # noqa: ANN001
    """Prefer the dialect's own compiler: DATETIME is not a Postgres type, and a
    hard-coded map would silently emit invalid DDL when DATABASE_URL is Postgres."""
    try:
        return str(column.type.compile(dialect=dialect))
    except Exception:                              # pragma: no cover - exotic types
        name = type(column.type).__name__.upper()
        for key, sql in _TYPE_SQL.items():
            if name.startswith(key):
                if key == "VARCHAR":
                    length = getattr(column.type, "length", None)
                    return f"VARCHAR({length})" if length else "VARCHAR"
                return sql
        return "TEXT"


def ensure_schema(engine: Engine) -> list[str]:
    """Return the list of columns that had to be added."""
    added: list[str] = []
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue                              # create_all has made it
        current = {col["name"] for col in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in current:
                continue
            if not column.nullable and column.default is None and not column.primary_key:
                log.warning("skipping NOT NULL column without default: %s.%s",
                            table.name, column.name)
                continue
            statement = (f"ALTER TABLE {table.name} ADD COLUMN {column.name} "
                         f"{_sql_type(column, engine.dialect)}")
            with engine.begin() as conn:
                conn.execute(text(statement))
            added.append(f"{table.name}.{column.name}")
            log.info("migration: added %s.%s", table.name, column.name)
    return added
