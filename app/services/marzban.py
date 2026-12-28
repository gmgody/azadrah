"""Marzban-compatible panel adapter.

Marzban (and X-UI forks that copy its API) expose:

    POST /api/user            -> create a user with data_limit + expire
    GET  /api/user/{username} -> {"used_traffic": bytes, "data_limit": bytes, "expire": ts,
                                   "subscription_url": "/sub/..."}

That is what makes "config created automatically with an exact quota and expiry,
and real usage numbers" possible: the panel enforces the quota, this app only
reads it back. Without such a panel the app falls back to handing out a static
config from a subscription list, where per-user usage cannot be measured — and
the UI says so instead of inventing numbers.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import httpx

from ..secrets_box import open_sealed
from ..models import Source

log = logging.getLogger("azadrah.marzban")


class PanelError(Exception):
    pass


def _base(source: Source) -> str:
    return source.url.rstrip("/")


def _headers(source: Source) -> dict:
    token = open_sealed(source.token_enc)
    if not token:
        raise PanelError("توکن پنل تنظیم نشده است")
    return {"Authorization": f"Bearer {token}", "accept": "application/json"}


def create_user(source: Source, username: str, data_limit_bytes: int, days: int,
                timeout: float = 20.0) -> dict:
    payload = {
        "username": username,
        "proxies": {"vless": {}},
        "inbounds": {},
        "expire": int((datetime.now(timezone.utc) + timedelta(days=days)).timestamp()),
        "data_limit": int(data_limit_bytes),
        "data_limit_reset_strategy": "no_reset",
        "status": "active",
        "note": "azadrah",
    }
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            res = client.post(f"{_base(source)}/api/user", json=payload, headers=_headers(source))
    except httpx.HTTPError as exc:
        raise PanelError(f"عدم دسترسی به پنل: {type(exc).__name__}") from exc
    if res.status_code not in (200, 201):
        raise PanelError(f"پنل خطا داد: HTTP {res.status_code}")
    data = res.json()
    link = data.get("subscription_url") or data.get("link") or ""
    if not link:
        raise PanelError("پنل لینک اشتراک برنگرداند")
    if link.startswith("/"):
        link = f"{_base(source)}{link}"
    return {"username": data.get("username", username), "subscription_url": link,
            "data_limit": int(data.get("data_limit") or data_limit_bytes),
            "expires_at": datetime.fromtimestamp(int(data.get("expire") or 0), timezone.utc)
            if data.get("expire") else None}


def usage(source: Source, username: str, timeout: float = 15.0) -> dict | None:
    """Return {'used': bytes, 'limit': bytes, 'expires_at': dt|None} or None."""
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            res = client.get(f"{_base(source)}/api/user/{username}", headers=_headers(source))
    except httpx.HTTPError:
        return None
    if res.status_code != 200:
        return None
    data = res.json()
    expire = data.get("expire")
    return {
        "used": int(data.get("used_traffic") or 0),
        "limit": int(data.get("data_limit") or 0),
        "expires_at": datetime.fromtimestamp(int(expire), timezone.utc) if expire else None,
    }
