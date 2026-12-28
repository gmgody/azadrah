"""Turning a paid order (or the free test slot) into a working config.

Two delivery paths, chosen by what the operator actually owns:

1. **Panel path (preferred).** If an authorised panel source exists, a dedicated
   account is created on it with exactly the purchased data limit and expiry.
   The panel enforces the quota and reports real usage, so "used / remaining"
   on this site is a measurement, not a guess.
2. **Pool path.** Otherwise an approved, probed, unused config is taken from the
   inventory. It works, but per-user usage cannot be measured from here — the UI
   says so instead of inventing a number.

In both paths nothing is handed over before a probe has succeeded in this cycle.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..config import settings
from ..models import Order, Source, TestAllocation, User
from . import inventory, marzban

log = logging.getLogger("azadrah.delivery")


class OutOfStock(Exception):
    """No deliverable config right now; nothing must be charged or consumed."""


def panel_source(db) -> Source | None:
    """An authorised, enabled panel source with a token."""
    return db.scalars(select(Source).where(Source.kind == "marzban", Source.enabled.is_(True),
                                           Source.authorized.is_(True))).first()


def _panel_username(prefix: str, user: User) -> str:
    return f"{prefix}{user.id}-{secrets.token_hex(3)}"


def deliver_order(db, order: Order, user: User) -> dict:
    """Provision the purchased volume/time. Raises OutOfStock when nothing is usable."""
    source = panel_source(db)
    if source is not None:
        try:
            created = marzban.create_user(source, _panel_username("azd", user),
                                          data_limit_bytes=order.quota_bytes, days=order.days)
        except marzban.PanelError as exc:
            log.warning("panel provisioning failed: %s", exc)
            created = None
        if created:
            order.panel_source_id = source.id
            order.panel_username = created["username"]
            order.status = "delivered"
            order.delivered_at = datetime.now(timezone.utc)
            order.expires_at = created.get("expires_at") or (
                datetime.now(timezone.utc) + timedelta(days=order.days))
            order.note = f"panel:{source.name}"
            return {"mode": "panel", "uri": created["subscription_url"],
                    "measured": True, "quota_bytes": created["data_limit"],
                    "expires_at": order.expires_at}

    row = inventory.pick_available(db)
    if row is None:
        raise OutOfStock()
    row.assigned_user_id = user.id
    row.sellable = False
    order.config_id = row.id
    order.status = "delivered"
    order.delivered_at = datetime.now(timezone.utc)
    order.expires_at = datetime.now(timezone.utc) + timedelta(days=order.days)
    order.note = "pool"
    return {"mode": "pool", "uri": row.uri, "measured": False,
            "quota_bytes": order.quota_bytes, "expires_at": order.expires_at}


def deliver_test(db, user: User) -> dict:
    """The one 50 MB test slot. Same two paths, hard-capped quota."""
    expires = datetime.now(timezone.utc) + timedelta(hours=settings.test_ttl_hours)
    source = panel_source(db)
    if source is not None:
        try:
            created = marzban.create_user(source, _panel_username("tst", user),
                                          data_limit_bytes=settings.test_quota_bytes, days=1)
        except marzban.PanelError as exc:
            log.warning("test provisioning failed: %s", exc)
            created = None
        if created:
            alloc = TestAllocation(user_id=user.id, quota_bytes=settings.test_quota_bytes,
                                   source_measured=True, expires_at=expires,
                                   panel_source_id=source.id, panel_username=created["username"],
                                   link=created["subscription_url"])
            db.add(alloc)
            db.flush()
            return {"mode": "panel", "uri": created["subscription_url"], "measured": True,
                    "expires_at": expires}

    row = inventory.pick_available(db)
    if row is None:
        raise OutOfStock()
    row.assigned_user_id = user.id
    row.sellable = False
    alloc = TestAllocation(user_id=user.id, config_id=row.id, link=row.uri,
                           quota_bytes=settings.test_quota_bytes, source_measured=False,
                           expires_at=expires)
    db.add(alloc)
    db.flush()
    return {"mode": "pool", "uri": row.uri, "measured": False, "expires_at": expires}


def usage_for(db, *, panel_source_id: int | None, panel_username: str,
              fallback_used: int = 0) -> dict:
    """Real usage when a panel is behind the config, else the app's own accounting."""
    if panel_source_id and panel_username:
        source = db.get(Source, panel_source_id)
        if source is not None:
            data = marzban.usage(source, panel_username)
            if data:
                return {"used_bytes": data["used"], "limit_bytes": data["limit"],
                        "expires_at": data["expires_at"], "measured": True}
            return {"used_bytes": fallback_used, "limit_bytes": 0,
                    "expires_at": None, "measured": False}
    return {"used_bytes": fallback_used, "limit_bytes": 0, "expires_at": None, "measured": False}
