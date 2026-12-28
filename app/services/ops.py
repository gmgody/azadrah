"""Operations surface: public identity, self-registration and metrics.

On a real host (Render, Fly, an Iranian server) the app has a *permanent* address
of its own, so it can announce itself: it registers that address as the first
mirror, rewrites the two permanent pages, and exposes metrics a monitor can
scrape. On the dev box none of this fires and nothing changes.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from sqlalchemy import func, select

from ..config import settings
from ..db import session_scope
from . import mirrors

log = logging.getLogger("azadrah.ops")

ROOT = Path(__file__).resolve().parent.parent.parent
_last_publish = 0.0
PUBLISH_EVERY = int(os.getenv("AZD_PUBLISH_SECONDS", "600"))


def public_url() -> str:
    """The address our host gave us, if this is a real deployment."""
    for name in ("AZD_PUBLIC_URL", "RENDER_EXTERNAL_URL", "PUBLIC_URL"):
        value = os.getenv(name, "").strip().rstrip("/")
        if value.startswith("http"):
            return value
    return ""


def register_self() -> bool:
    """Make the host's own address the first (permanent) mirror."""
    url = public_url()
    if not url:
        return False
    items = [m for m in mirrors.load() if m.get("url") != url]
    mirrors.save([{"url": url, "source": "host", "checked_at": time.time(),
                   "permanent": True}] + items)
    return True


def publish_pages() -> bool:
    """Rewrite deed.page + telegra.ph from inside the app (throttled)."""
    global _last_publish
    url = public_url()
    if not url or time.time() - _last_publish < PUBLISH_EVERY:
        return False
    _last_publish = time.time()
    env = {**os.environ, "AZD_PUBLIC_URL": url, "AZD_LOCAL_API": url}
    ok = False
    for script in ("publish_github_pages.py", "publish_pointer.py", "publish_telegraph.py"):
        path = ROOT / "deploy" / script
        if not path.exists():
            continue
        try:
            result = subprocess.run([sys.executable, str(path), "--quiet"],
                                    capture_output=True, text=True, timeout=120, env=env)
            tail = ((result.stdout or "") + (result.stderr or "")).strip().splitlines()
            log.info("%s: %s", script, tail[-1] if tail else result.returncode)
            ok = ok or result.returncode == 0
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("%s failed: %s", script, type(exc).__name__)
    return ok


def metrics() -> dict:
    """Counters a monitor or a human can read without opening the database."""
    from ..models import Code, Config, Order, User  # local import avoids cycles

    with session_scope() as db:
        counts = {
            "users": db.scalar(select(func.count()).select_from(User)) or 0,
            "orders": db.scalar(select(func.count()).select_from(Order)) or 0,
            "codes": db.scalar(select(func.count()).select_from(Code)) or 0,
            "configs": db.scalar(select(func.count()).select_from(Config)) or 0,
            "approved": db.scalar(select(func.count()).select_from(Config)
                                  .where(Config.status == "approved")) or 0,
            "available": db.scalar(select(func.count()).select_from(Config)
                                   .where(Config.status == "approved",
                                          Config.sellable.is_(True),
                                          Config.assigned_user_id.is_(None))) or 0,
        }
    started = time.time() - _started_at
    return {
        "uptime_seconds": int(started),
        "env": settings.env,
        "version": settings.version,
        "public_url": public_url() or None,
        "mirrors": len(mirrors.load()),
        "refresh_seconds": settings.refresh_seconds,
        "counts": counts,
    }


_started_at = time.time()
