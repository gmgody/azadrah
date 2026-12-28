"""The mirror registry that keeps the advertised addresses honest."""
from __future__ import annotations

import json
from pathlib import Path

from app.config import settings
from app.services import mirrors


def _reset():
    path = Path(settings.data_dir) / "mirrors.json"
    if path.exists():
        path.unlink()


def test_loopback_addresses_are_never_advertised(client):
    _reset()
    mirrors.replace(["http://127.0.0.1:8010", "http://localhost:8010",
                     "https://real.trycloudflare.com"])
    assert mirrors.urls() == ["https://real.trycloudflare.com"]
    body = client.get("/api/mirrors").json()
    assert body["mirrors"] == ["https://real.trycloudflare.com"]
    assert body["primary"] == "https://real.trycloudflare.com"


def test_registry_persists_across_restarts():
    _reset()
    mirrors.replace(["https://a.trycloudflare.com", "https://b.lhr.life"])
    stored = json.loads((Path(settings.data_dir) / "mirrors.json").read_text())
    assert [item["url"] for item in stored["mirrors"]] == ["https://a.trycloudflare.com",
                                                          "https://b.lhr.life"]
    assert mirrors.urls() == ["https://a.trycloudflare.com", "https://b.lhr.life"]


def test_register_moves_an_address_to_the_front_without_duplicating():
    _reset()
    mirrors.replace(["https://a.trycloudflare.com", "https://b.lhr.life"])
    mirrors.register("https://b.lhr.life", source="supervisor")
    assert mirrors.urls() == ["https://b.lhr.life", "https://a.trycloudflare.com"]


def test_list_is_capped():
    _reset()
    urls = [f"https://m{index}.trycloudflare.com" for index in range(12)]
    items = mirrors.replace(urls)
    assert len(items) == mirrors.MAX_MIRRORS
    assert len(mirrors.urls()) <= mirrors.MAX_MIRRORS


def test_owner_endpoint_publishes_and_requires_the_key(client, owner_headers):
    _reset()
    payload = {"urls": ["https://live.trycloudflare.com", "http://127.0.0.1:8010"],
               "source": "supervisor"}
    assert client.post("/api/owner/mirrors", json=payload).status_code == 401
    granted = client.post("/api/owner/mirrors", json=payload, headers=owner_headers)
    assert granted.status_code == 200, granted.text
    assert client.get("/api/mirrors").json()["mirrors"] == ["https://live.trycloudflare.com"]
    listed = client.get("/api/owner/mirrors", headers=owner_headers).json()
    assert listed["urls"] == ["https://live.trycloudflare.com"]
