"""First-boot bootstrap: generate the 300 codes per plan and write the owner CSV.

Codes are stored hashed; the plaintext exists only in `data/codes/<plan>.csv`
(mode 600) which the owner downloads once from the owner console and then keeps
offline. Generating them is idempotent: existing codes are never re-created.
"""
from __future__ import annotations

import logging

from sqlalchemy import func, select

from .config import settings
from .models import Code, Source
from .services import codes as code_service
from .services import pricing

log = logging.getLogger("azadrah.seed")


def ensure_codes(db, per_plan: int | None = None, only_missing: bool = True) -> dict:
    per_plan = per_plan or settings.codes_per_plan
    made = {}
    for plan in pricing.catalogue():
        code = plan["plan_code"]
        have = int(db.scalar(select(func.count()).select_from(Code)
                             .where(Code.plan_code == code)) or 0)
        if only_missing and have >= per_plan:
            continue
        to_make = per_plan - have if only_missing else per_plan
        if to_make <= 0:
            continue
        plain = code_service.generate_batch(db, code, count=to_make)
        path = code_service.write_csv(code, plain)
        made[code] = {"count": to_make, "file": path}
        log.info("generated %s codes for %s -> %s", to_make, code, path)
    return made


def ensure_github_sources(db) -> list[str]:
    """Register the public free-config repositories as automatic sources.

    Idempotent: a repo already registered by URL is left alone (its last_fetch
    state must survive restarts). The engine then refreshes and re-probes them on
    every cycle with no human in the loop.
    """
    if not settings.auto_github:
        return []
    made: list[str] = []
    for url in settings.github_sources:
        existing = db.scalar(select(Source).where(Source.url == url))
        if existing is not None:
            continue
        repo = url.split("/")[4] if len(url.split("/")) > 4 else url
        db.add(Source(name=f"GitHub · {repo}"[:60], url=url, kind="github",
                      authorized=True, enabled=True))
        made.append(url)
    return made


def ensure_demo_source(db) -> bool:
    """A self-owned sample feed so the probe pipeline is visibly alive.

    Its configs are approved by a real TCP probe but flagged non-sellable, so
    they can never be delivered to a buyer.
    """
    import os
    if os.getenv("AZD_SEED_DEMO", "1") != "1":
        return False
    from .models import Source
    existing = db.scalar(select(Source).where(Source.demo.is_(True)))
    if existing is not None:
        return False
    db.add(Source(name="فید نمونهٔ خود سامانه (غیرقابل فروش)", kind="demo",
                  url="inline://demo", authorized=True, demo=True,
                  notes="فقط برای نمایش زندهٔ موتور کشف/تست؛ هرگز فروخته نمی‌شود"))
    return True


def run_seed() -> dict:
    from .db import session_scope
    with session_scope() as db:
        created = ensure_codes(db)
        made_demo = ensure_demo_source(db)
        made_github = ensure_github_sources(db)
    return {"codes_generated": created, "plans": len(pricing.catalogue()),
            "demo_source_created": made_demo, "github_sources_added": made_github}
