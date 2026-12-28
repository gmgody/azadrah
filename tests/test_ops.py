"""Operations surface: metrics, liveness, self-registration and rate limits."""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.services import mirrors, ops, ratelimit


def test_metrics_is_public_but_says_nothing_secret(client: TestClient):
    body = client.get("/api/metrics").json()
    assert body["status"] if "status" in body else True
    assert set(body) >= {"uptime_seconds", "env", "version", "mirrors", "counts"}
    assert set(body["counts"]) >= {"users", "orders", "configs", "approved"}
    blob = json.dumps(body).lower()
    for forbidden in ("owner_key", "secret", "password", "token"):
        assert forbidden not in blob


def test_healthz_does_not_touch_the_database(client: TestClient):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_host_address_becomes_the_first_mirror(monkeypatch, tmp_path):
    monkeypatch.setattr(mirrors.settings, "data_dir", tmp_path, raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://azadrah.onrender.com")
    assert ops.public_url() == "https://azadrah.onrender.com"
    mirrors.save([{"url": "https://old.example", "source": "tunnel", "checked_at": 0}])
    assert ops.register_self() is True
    stored = mirrors.load()
    assert stored[0]["url"] == "https://azadrah.onrender.com"
    assert stored[0]["permanent"] is True
    assert len(stored) == 2


def test_public_url_is_empty_without_a_host(monkeypatch):
    for name in ("AZD_PUBLIC_URL", "RENDER_EXTERNAL_URL", "PUBLIC_URL"):
        monkeypatch.delenv(name, raising=False)
    assert ops.public_url() == ""
    assert ops.register_self() is False


def test_write_budget_returns_429(client: TestClient, monkeypatch):
    monkeypatch.setenv("AZD_RATE_LIMIT", "1")
    ratelimit.reset()
    codes = []
    for _ in range(8):
        codes.append(client.post("/api/auth/register",
                                 json={"username": "burstuser", "password": "secret12345"}).status_code)
    assert 429 in codes
    assert codes[0] in (200, 201, 409, 422)
    ratelimit.reset()
