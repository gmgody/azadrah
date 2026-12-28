"""The owner console: one key-protected surface, no admin panel.

Deliberately small — what an operator without a payment gateway actually needs:
register the authorised config source, pull the code list to hand out in Eitaa,
see open orders, and add AI keys.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..config import settings
from ..deps import DbSession, OwnerAuth
from ..models import AuditLog, Code, Config, Order, Source, User
from ..secrets_box import seal
from ..seed import ensure_codes
from ..services import ai, inventory, mirrors as mirror_store, pricing
from ..services import codes as code_service

router = APIRouter(tags=["owner"])


class SourceIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    kind: str = Field(default="subscription", pattern="^(subscription|marzban)$")
    url: str = Field(min_length=8, max_length=500)
    token: str = Field(default="", max_length=400)
    authorized: bool = True
    notes: str = Field(default="", max_length=200)


class CodesIn(BaseModel):
    plan_code: str = Field(default="all", max_length=24)
    count: int = Field(default=300, ge=1, le=1000)


class AiKeyIn(BaseModel):
    slug: str = Field(min_length=2, max_length=40)
    key: str = Field(min_length=8, max_length=400)


@router.get("/api/owner/stats")
def stats(_: OwnerAuth, db: DbSession):
    return {
        "users": int(db.scalar(select(func.count()).select_from(User)) or 0),
        "orders": int(db.scalar(select(func.count()).select_from(Order)) or 0),
        "awaiting_payment": int(db.scalar(select(func.count()).select_from(Order)
                                          .where(Order.status == "awaiting_payment")) or 0),
        "delivered": int(db.scalar(select(func.count()).select_from(Order)
                                   .where(Order.status == "delivered")) or 0),
        "codes_total": int(db.scalar(select(func.count()).select_from(Code)) or 0),
        "codes_used": int(db.scalar(select(func.count()).select_from(Code)
                                    .where(Code.used_at.isnot(None))) or 0),
        "inventory": inventory.stats(db),
        "configured_ai": ai.configured_slugs(db),
        "engine": {"scheduler_alive": inventory.state.last_cycle_at is not None,
                   "last_cycle_at": inventory.state.last_cycle_at.isoformat()
                   if inventory.state.last_cycle_at else None,
                   "last_summary": inventory.state.last_summary},
    }


@router.get("/api/owner/sources")
def list_sources(_: OwnerAuth, db: DbSession):
    rows = db.scalars(select(Source).order_by(Source.id)).all()
    return [{"id": s.id, "name": s.name, "kind": s.kind, "url": s.url,
             "authorized": s.authorized, "enabled": s.enabled,
             "configs": int(db.scalar(select(func.count()).select_from(Config)
                                      .where(Config.source_id == s.id)) or 0),
             "last_fetch_at": s.last_fetch_at.isoformat() if s.last_fetch_at else None,
             "last_error": s.last_error, "notes": s.notes} for s in rows]


@router.post("/api/owner/sources", status_code=201)
def add_source(payload: SourceIn, _: OwnerAuth, db: DbSession):
    if not payload.url.startswith(("http://", "https://")):
        raise HTTPException(422, "آدرس منبع باید http(s) باشد.")
    source = Source(name=payload.name, kind=payload.kind, url=payload.url,
                    token_enc=seal(payload.token), authorized=payload.authorized,
                    notes=payload.notes)
    db.add(source)
    db.add(AuditLog(actor="owner", action="source.add", target=payload.name,
                    meta=f"{payload.kind} authorized={payload.authorized}"))
    db.commit()
    return {"id": source.id, "ok": True}


@router.delete("/api/owner/sources/{source_id}")
def delete_source(source_id: int, _: OwnerAuth, db: DbSession):
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(404, "منبع یافت نشد.")
    db.delete(source)
    db.commit()
    return {"ok": True}


@router.post("/api/owner/run")
def run_cycle(_: OwnerAuth, db: DbSession):
    return inventory.refresh_all(db)


@router.post("/api/owner/codes/generate", status_code=201)
def generate_codes(payload: CodesIn, _: OwnerAuth, db: DbSession):
    plans = (list(pricing.catalogue()) if payload.plan_code == "all"
             else [p for p in pricing.catalogue() if p["plan_code"] == payload.plan_code])
    if not plans:
        raise HTTPException(422, "پلن یافت نشد.")
    made = ensure_codes(db, per_plan=payload.count)
    db.commit()
    detail = made if made else {"note": f"هر پلن از قبل {payload.count} کد دارد."}
    return {"ok": True, "detail": detail}


@router.get("/api/owner/codes/{plan_code}.csv")
def download_codes(plan_code: str, _: OwnerAuth):
    path = settings.data_dir / "codes" / f"{plan_code}.csv"
    if not path.exists():
        raise HTTPException(404, "برای این پلن فایل کدی ساخته نشده است.")
    return Response(content=path.read_text(encoding="utf-8"), media_type="text/csv",
                    headers={"content-disposition": f'attachment; filename="{plan_code}.csv"'})


@router.post("/api/owner/orders/{reference}/code")
def issue_order_code(reference: str, _: OwnerAuth, db: DbSession):
    """The code the owner must send to this buyer over Eitaa (idempotent)."""
    order = db.scalar(select(Order).where(Order.reference == reference.upper()))
    if order is None:
        raise HTTPException(404, "سفارش یافت نشد.")
    if order.status == "delivered":
        raise HTTPException(409, "این سفارش قبلاً با کد تحویل شده است.")
    try:
        issued = code_service.reserve_for_order(db, order)
    except code_service.CodeError as exc:
        raise HTTPException(409, str(exc)) from exc
    db.add(AuditLog(actor="owner", action="code.issue", target=order.reference,
                    meta=f"plan={order.plan_code} reused={issued['reused']}"))
    db.commit()
    return {"ok": True, "reference": order.reference, "plan_code": issued["plan_code"],
            "code": issued["code"], "reused": issued["reused"],
            "note": ("همین کد قبلاً برای این سفارش صادر شده بود."
                     if issued["reused"] else
                     "این کد را در ایتا برای خریدار بفرستید؛ یک‌بارمصرف است.")}


@router.get("/api/owner/codes/txt/{plan_code}.txt")
def download_codes_txt(plan_code: str, _: OwnerAuth):
    path = settings.data_dir / "codes_txt" / f"{plan_code}.txt"
    if not path.exists():
        raise HTTPException(404, "برای این پلن فایل متنی ساخته نشده است؛ "
                                 "python deploy/export_codes.py --per-plan 200 را اجرا کنید.")
    return Response(content=path.read_text(encoding="utf-8"), media_type="text/plain; charset=utf-8",
                    headers={"content-disposition": f'attachment; filename="{plan_code}.txt"'})


@router.get("/api/owner/codes/all.txt")
def download_all_codes(_: OwnerAuth):
    path = settings.data_dir / "codes_txt" / "همه-کدها.txt"
    if not path.exists():
        raise HTTPException(404, "فایل کدها ساخته نشده است.")
    return Response(content=path.read_text(encoding="utf-8"), media_type="text/plain; charset=utf-8",
                    headers={"content-disposition": 'attachment; filename="azadrah-codes.txt"'})


@router.get("/api/owner/orders/{reference}/offline.html")
def order_offline_pack(reference: str, _: OwnerAuth, db: DbSession):
    """One self-contained file per order — the only delivery that works when the
    national intranet cuts every foreign host: send this HTML as a file in Eitaa."""
    from ..services.site_page import render as render_site

    order = db.scalars(select(Order).where(Order.reference == reference)).first()
    if order is None:
        raise HTTPException(404, "چنین سفارشی نیست.")
    plans = pricing.catalogue()
    config_uri = ""
    if order.status == "delivered":
        cfg = db.get(Config, order.config_id) if getattr(order, "config_id", None) else None
        config_uri = getattr(cfg, "uri", "") or ""
    # Codes are stored hashed, so the plain text is never recoverable here —
    # by design. The owner keeps the code they sent; the pack never leaks it.
    code = ""
    page = render_site([], plans,
                       card=os.getenv("AZD_CARD_NUMBER", "6037991928521081"),
                       eitaa=os.getenv("AZD_EITAA_ID", "Tp11zz"),
                       offline=True, config_uri=config_uri,
                       order_ref=order.reference, code=code)
    return Response(content=page, media_type="text/html; charset=utf-8",
                    headers={"content-disposition":
                             f'attachment; filename="azadrah-{order.reference}.html"'})


@router.get("/api/owner/orders")
def orders(_: OwnerAuth, db: DbSession, state: str = ""):
    stmt = select(Order).order_by(Order.created_at.desc()).limit(200)
    if state:
        stmt = stmt.where(Order.status == state)
    return [{"reference": o.reference, "status": o.status, "plan_code": o.plan_code,
             "price_toman": o.price_toman, "user_id": o.user_id,
             "created_at": o.created_at.isoformat() if o.created_at else None,
             "delivered_at": o.delivered_at.isoformat() if o.delivered_at else None,
             "code_issued": code_service.reservation_for_order(db, o.id) is not None}
            for o in db.scalars(stmt).all()]


class MirrorsIn(BaseModel):
    urls: list[str] = Field(default_factory=list, max_length=6)
    source: str = Field(default="owner", max_length=40)


@router.post("/api/owner/mirrors")
def set_mirrors(payload: MirrorsIn, _: OwnerAuth, db: DbSession):
    """The supervisor (or the owner) publishes addresses that just answered."""
    try:
        items = mirror_store.replace(payload.urls, source=payload.source)
    except ValueError as exc:                      # pragma: no cover - defensive
        raise HTTPException(422, str(exc)) from exc
    db.add(AuditLog(actor="owner", action="mirrors.set", meta=f"{len(items)} urls"))
    db.commit()
    return {"ok": True, "mirrors": items}


@router.get("/api/owner/mirrors")
def get_mirrors(_: OwnerAuth):
    return {"urls": mirror_store.urls(), "stored": mirror_store.load()}


@router.post("/api/owner/ai-key")
def set_ai_key(payload: AiKeyIn, _: OwnerAuth, db: DbSession):
    if payload.slug not in ai.PROVIDERS:
        raise HTTPException(422, "ارائه‌دهندهٔ ناشناخته.")
    ai.set_key(db, payload.slug, payload.key)
    db.add(AuditLog(actor="owner", action="ai.key", target=payload.slug))
    db.commit()
    return {"ok": True, "configured": ai.configured_slugs(db)}


@router.get("/api/owner/code-quality")
def code_quality(_: OwnerAuth):
    """A self-check on the code format the buyer will type."""
    sample = code_service.build("10001", 1)
    return {"sample": sample, "valid": code_service.is_valid(sample),
            "length": len(sample), "random_guess_acceptance": "1 in 10 (Luhn)"}
