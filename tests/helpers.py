"""Shared test helpers (kept out of conftest so tests can import them)."""
from __future__ import annotations

import hashlib

from app.db import session_scope
from app.models import Config, Source


def register(client, username="ali_77", password="Passw0rd!", fingerprint="fp-1"):
    return client.post("/api/auth/register",
                       json={"username": username, "password": password, "fingerprint": fingerprint})


def add_source(db, name="تست", url="https://example.invalid/sub", kind="subscription",
               authorized=True, token_enc=""):
    source = Source(name=name, url=url, kind=kind, authorized=authorized, token_enc=token_enc)
    db.add(source)
    db.commit()
    return source


def add_config(db, source_id, uri, status="approved", sellable=True, host="45.12.34.56", port=443):
    row = Config(source_id=source_id, uri=uri,
                 fingerprint=hashlib.sha256(uri.encode()).hexdigest(),
                 protocol="vless", host=host, port=port, status=status, sellable=sellable)
    db.add(row)
    db.commit()
    return row


def seed_stock():
    with session_scope() as db:
        source = add_source(db)
        row = add_config(db, source.id, "vless://uuid@45.12.34.56:443?security=tls#DE-1")
        return {"source_id": source.id, "config_id": row.id, "uri": row.uri}
