"""Test bootstrap: an isolated data directory and a fixed owner key."""
from __future__ import annotations

import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="azd-test-")
os.environ.setdefault("AZD_DATA_DIR", _TMP)
os.environ.setdefault("AZD_SECRET_KEY", "test-secret-key-for-azadrah-tests-0123456789")
os.environ.setdefault("AZD_OWNER_KEY", "test-owner-key")
os.environ.setdefault("AZD_REFRESH_SECONDS", "60")
os.environ.setdefault("AZD_RATE_LIMIT", "0")      # the HTTP budget is tested on its own

import pytest                      # noqa: E402
from fastapi.testclient import TestClient   # noqa: E402

from app.db import Base, engine, init_db   # noqa: E402
from app.main import app                                   # noqa: E402


@pytest.fixture(autouse=True)
def clean_db():
    """Every test starts from an empty database (the schema stays, the rows go)."""
    from app.deps import code_limiter, login_limiter, register_limiter, test_limiter
    from app.services import ratelimit
    for limiter in (register_limiter, login_limiter, code_limiter, test_limiter):
        limiter.reset()                     # per-IP windows must not leak across tests
    ratelimit.reset()
    init_db()
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        for table in reversed(Base.metadata.sorted_tables):
            conn.exec_driver_sql(f"DELETE FROM {table.name}")
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def owner_headers():
    return {"X-Owner-Key": "test-owner-key"}


@pytest.fixture()
def stocked():
    """One authorised source with one approved config, ready to be delivered."""
    from tests.helpers import seed_stock
    return seed_stock()
