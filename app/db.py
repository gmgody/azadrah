"""SQLite (WAL) persistence with a session helper and clean shutdown."""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

log = logging.getLogger("azadrah.db")

_url = os.getenv("DATABASE_URL", "").strip() or f"sqlite:///{settings.data_dir / 'azadrah.db'}"
_is_sqlite = _url.startswith("sqlite")

engine = create_engine(
    _url,
    future=True,
    pool_pre_ping=True,
    connect_args={"check_same_thread": False, "timeout": 30} if _is_sqlite else {},
)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _rec):        # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()

# autoflush keeps read-after-write inside one session honest (stats, picks)
SessionLocal = sessionmaker(bind=engine, autoflush=True, expire_on_commit=False, future=True)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from . import models as _models
    from .migrations import ensure_schema
    _ = _models                      # registers the mappers on Base.metadata
    Base.metadata.create_all(bind=engine)
    ensure_schema(engine)            # forward-only column additions


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ping() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:                       # noqa: BLE001
        return False


def shutdown_db() -> None:
    """Checkpoint the WAL and drop pooled connections (called on SIGTERM)."""
    try:
        if _is_sqlite:
            with engine.connect() as conn:
                conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception:                       # noqa: BLE001
        log.warning("WAL checkpoint on shutdown failed", exc_info=False)
    finally:
        engine.dispose()
