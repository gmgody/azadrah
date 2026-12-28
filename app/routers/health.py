"""Health, mirrors and the public bootstrap payload."""
from __future__ import annotations

import time

from fastapi import APIRouter
from sqlalchemy import func, select

from ..config import settings
from ..db import ping
from ..deps import DbSession
from ..models import Order, User
from ..services import ai, inventory, mirrors as mirror_store
from ..services.scheduler import scheduler

router = APIRouter(prefix="/api", tags=["system"])
STARTED_AT = time.time()


@router.get("/health")
def health(db: DbSession):
    db_ok = ping()
    counts = inventory.stats(db)
    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.app_name,
        "version": settings.version,
        "uptime_seconds": int(time.time() - STARTED_AT),
        "database": "up" if db_ok else "down",
        "engine": {
            "scheduler_alive": scheduler.alive,
            "interval_seconds": settings.refresh_seconds,
            "last_cycle_at": inventory.state.last_cycle_at.isoformat()
            if inventory.state.last_cycle_at else None,
            "last_cycle_duration_ms": inventory.state.last_cycle_duration_ms,
            "last_summary": inventory.state.last_summary,
        },
        "inventory": counts,
        "ai": {"registered": len(ai.PROVIDERS), "configured": len(ai.configured_slugs(db))},
        "users": int(db.scalar(select(func.count()).select_from(User)) or 0),
        "orders": int(db.scalar(select(func.count()).select_from(Order)) or 0),
    }


@router.get("/mirrors")
def mirrors(db: DbSession):
    """Alternative addresses, so a blocked user has somewhere else to go.

    This is honesty, not immunity: mirrors raise the cost of blocking, they do
    not make blocking impossible, and no service can survive a full national
    shutdown at the network layer.
    """
    live = mirror_store.urls()
    checked = {item["url"]: item.get("checked_at") for item in mirror_store.load()}
    return {
        "primary": live[0] if live else "",
        "mirrors": live,
        "mirror_status": [{"url": url, "checked_at": checked.get(url)} for url in live],
        "portal": settings.portal_url,
        "eitaa": settings.eitaa_channel,
        "advice": [
            "اگر سایت باز نشد، آدرس‌های بالا را امتحان کنید.",
            "آدرس‌های جدید در کانال ایتا اعلام می‌شود: " + settings.eitaa_channel,
            "این صفحه را با Ctrl+D ذخیره کنید تا آدرس‌ها همیشه در دسترس باشند.",
        ],
        "limits": "هیچ سرویسی نمی‌تواند تضمین کند در قطعی کامل ارتباطات بین‌المللی (اینترنت ملی) "
                  "دسترسی برقرار بماند؛ این ادعا در این سایت مطرح نمی‌شود.",
    }


@router.get("/bootstrap")
def bootstrap(db: DbSession):
    """One call the single-page app needs on first paint."""
    stats = inventory.stats(db)
    return {
        "app": settings.app_name, "version": settings.version,
        "registration_open": settings.registration_open,
        "inventory": stats, "available": stats["available"] > 0,
        "ai_ready": bool(ai.configured_slugs(db)),
        "ai_providers": len(ai.PROVIDERS),
        "payment": {"card_number": settings.card_number, "card_holder": settings.card_holder,
                    "eitaa_id": settings.eitaa_id, "eitaa_url": settings.eitaa_channel},
        "test_quota_mb": round(settings.test_quota_bytes / 1024 ** 2, 1),
        "refresh_seconds": settings.refresh_seconds,
        "anchor": {"gb": settings.price_base_gb, "days": 1, "price_toman": settings.price_base_toman},
    }
