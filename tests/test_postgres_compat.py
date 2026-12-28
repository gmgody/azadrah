"""The Hugging Face + Neon path puts the app on Postgres, so the schema and the
forward-only migration DDL must compile for that dialect — without a live server.
"""
from __future__ import annotations

from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateTable

from app.db import Base
from app.migrations import _sql_type


def test_every_table_compiles_for_postgres():
    dialect = postgresql.dialect()
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=dialect))
        assert "CREATE TABLE" in ddl
        assert "DATETIME" not in ddl.upper(), f"{table.name} uses a SQLite-only type"


def test_every_table_still_compiles_for_sqlite():
    for table in Base.metadata.sorted_tables:
        assert "CREATE TABLE" in str(CreateTable(table).compile(dialect=sqlite.dialect()))


def test_migration_types_follow_the_dialect():
    pg, lite = postgresql.dialect(), sqlite.dialect()
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            pg_type = _sql_type(column, pg).upper()
            lite_type = _sql_type(column, lite).upper()
            assert "DATETIME" not in pg_type, f"{table.name}.{column.name} -> {pg_type}"
            if type(column.type).__name__.startswith("DateTime"):
                assert "TIMESTAMP" in pg_type
                assert "DATETIME" in lite_type


def test_postgres_driver_is_installed():
    """DATABASE_URL=postgresql://… must actually be usable on the deploy target."""
    import importlib.util
    assert importlib.util.find_spec("psycopg2") is not None, "add psycopg2-binary"
