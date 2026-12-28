"""Plans, orders, 11-digit code redemption, the free test slot and delivered configs."""
from __future__ import annotations

import secrets

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..config import settings
from ..deps import CurrentUser, DbSession, code_limiter, test_limiter
from ..models import AuditLog, Config, Order, Source, TestAllocation, UsageReport
from ..services import codes as code_service
from ..services import delivery, inventory, pricing

router = APIRouter(prefix="/api", tags=["shop"])

REFERENCE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class OrderIn(BaseModel):
    plan_code: str = Field(min_length=3, max_length=24)


class RedeemIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)


class ReportIn(BaseModel):
    megabytes: float = Field(ge=0, le=100_000)


def _new_reference(db) -> str:
    for _ in range(20):
        ref = "AZ" + "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(6))
        if not db.scalar(select(Order).where(Order.reference == ref)):
            return ref
    raise HTTPException(503, "ساخت شماره سفارش ناموفق بود؛ دوباره تلاش کنید.")


# ------------------------------------------------------------------ plans ----
@router.get("/plans")
def plans(db: DbSession):
    return {
        "plans": pricing.catalogue(),
        "volumes_gb": list(settings.volumes_gb),
        "durations_days": list(settings.durations_days),
        "anchor": {"gb": settings.price_base_gb, "days": 1,
                   "price_toman": settings.price_base_toman},
        "payment": {
            "card_number": settings.card_number,          # ASCII digits on purpose
            "card_holder": settings.card_holder,
            "eitaa_id": settings.eitaa_id,
            "eitaa_url": settings.eitaa_channel,
            "steps": [
                "پلن دلخواه را انتخاب کنید تا مبلغ دقیق و شماره سفارش نمایش داده شود.",
                "مبلغ را به شماره کارت بالا واریز کنید و تصویر فیش را در ایتا برای همین آیدی بفرستید.",
                "پس از تأیید، یک کد ۱۱ رقمی دریافت می‌کنید.",
                "کد را در بخش «سفارش‌های من» وارد کنید تا کانفیگ تحویل داده شود.",
            ],
        },
        "inventory": inventory.stats(db),
    }


# ----------------------------------------------------------------- orders ----
@router.post("/orders", status_code=201)
def create_order(payload: OrderIn, user: CurrentUser, db: DbSession):
    plan = pricing.plan_or_none(payload.plan_code)
    if plan is None:
        raise HTTPException(422, "چنین پلنی وجود ندارد.")
    order = Order(reference=_new_reference(db), user_id=user.id, plan_code=plan["plan_code"],
                  gb=plan["gb"], days=plan["days"], price_toman=plan["price_toman"],
                  quota_bytes=plan["quota_bytes"], status="awaiting_payment")
    db.add(order)
    db.add(AuditLog(actor=user.username, action="order.create", target=order.reference,
                    meta=f"{plan['gb']}GB/{plan['days']}d/{plan['price_toman']}"))
    db.commit()
    return {"order": _order_out(order), "payment": {
        "card_number": settings.card_number, "card_holder": settings.card_holder,
        "eitaa_id": settings.eitaa_id, "eitaa_url": settings.eitaa_channel,
        "amount_toman": order.price_toman,
        "instruction": (f"مبلغ {order.price_toman:,} تومان را به کارت {settings.card_number} "
                        f"واریز کنید، تصویر فیش را با شماره سفارش {order.reference} در ایتا به "
                        f"@{settings.eitaa_id} بفرستید و کد ۱۱ رقمی را دریافت کنید."),
    }}


def _order_out(order: Order) -> dict:
    return {"reference": order.reference, "plan_code": order.plan_code, "gb": order.gb,
            "days": order.days, "price_toman": order.price_toman, "status": order.status,
            "created_at": order.created_at.isoformat() if order.created_at else None,
            "delivered_at": order.delivered_at.isoformat() if order.delivered_at else None,
            "expires_at": order.expires_at.isoformat() if order.expires_at else None,
            "measured": bool(order.panel_username)}


@router.get("/orders")
def my_orders(user: CurrentUser, db: DbSession):
    rows = db.scalars(select(Order).where(Order.user_id == user.id)
                      .order_by(Order.created_at.desc()).limit(50)).all()
    out = []
    for order in rows:
        item = _order_out(order)
        item["config_uri"] = ""
        if order.status == "delivered":
            item["config_uri"] = _uri_for(db, order)
            if order.panel_username:
                usage = delivery.usage_for(db, panel_source_id=order.panel_source_id,
                                           panel_username=order.panel_username,
                                           fallback_used=order.quota_bytes)
                item["usage"] = usage
        out.append(item)
    return out


def _uri_for(db, order: Order) -> str:
    """The subscription URL (panel path) or the raw config URI (pool path)."""
    if order.panel_username:
        alloc = db.scalar(select(TestAllocation).where(TestAllocation.panel_username == order.panel_username))
        if alloc and alloc.link:
            return alloc.link
        source = db.get(Source, order.panel_source_id) if order.panel_source_id else None
        return f"{source.url.rstrip('/')}/sub/{order.panel_username}" if source else ""
    if order.config_id:
        row = db.get(Config, order.config_id)
        return row.uri if row else ""
    return ""


@router.post("/orders/{reference}/redeem")
def redeem(reference: str, payload: RedeemIn, user: CurrentUser, db: DbSession):
    order = db.scalar(select(Order).where(Order.reference == reference.upper(),
                                          Order.user_id == user.id))
    if order is None:
        raise HTTPException(404, "سفارش یافت نشد.")
    if order.status == "delivered":
        raise HTTPException(409, "این سفارش قبلاً تحویل شده است.")
    code_limiter.check(f"code:{user.id}")

    try:
        row = code_service.check(db, payload.code, order.plan_code)
    except code_service.CodeError as exc:
        db.add(AuditLog(actor=user.username, action="code.reject", target=order.reference,
                        meta=str(exc)[:160]))
        db.commit()
        raise HTTPException(422, str(exc)) from exc

    try:
        delivered = delivery.deliver_order(db, order, user)
    except delivery.OutOfStock as exc:
        raise HTTPException(409, "کد شما ثبت شد اما موجودی کانفیگ تأییدشده الان صفر است. "
                                 "کد مصرف نشد؛ چند دقیقهٔ دیگر (پس از چرخهٔ اعتبارسنجی) دوباره بزنید.") from exc

    code_service.consume(db, row, user.id, order.id)
    order.code_id = row.id
    db.add(AuditLog(actor=user.username, action="code.redeem", target=order.reference,
                    meta=f"plan={order.plan_code} mode={order.note}"))
    db.commit()
    return {"ok": True, "order": _order_out(order), "config_uri": delivered["uri"],
            "quota_bytes": delivered["quota_bytes"], "measured": delivered["measured"],
            "expires_at": (delivered["expires_at"].isoformat()
                           if delivered.get("expires_at") else None)}


# ------------------------------------------------------------- test slot ----
@router.get("/test")
def test_state(user: CurrentUser, db: DbSession):
    alloc = db.scalar(select(TestAllocation).where(TestAllocation.user_id == user.id))
    if alloc is None:
        return {"claimed": False, "quota_bytes": settings.test_quota_bytes,
                "quota_mb": round(settings.test_quota_bytes / 1024 ** 2, 1),
                "ttl_hours": settings.test_ttl_hours,
                "available_now": inventory.stats(db)["available"] > 0,
                "note": "هر حساب یک کانفیگ تست ۵۰ مگابایتی می‌گیرد."}
    usage = delivery.usage_for(db, panel_source_id=alloc.panel_source_id,
                               panel_username=alloc.panel_username, fallback_used=alloc.used_bytes)
    used = usage["used_bytes"] if usage["measured"] else alloc.used_bytes
    quota = usage["limit_bytes"] or alloc.quota_bytes
    return {
        "claimed": True, "config_uri": alloc.link, "quota_bytes": quota,
        "used_bytes": used, "remaining_bytes": max(0, quota - used),
        "used_mb": round(used / 1024 ** 2, 2), "quota_mb": round(quota / 1024 ** 2, 2),
        "remaining_mb": round(max(0, quota - used) / 1024 ** 2, 2),
        "measured": usage["measured"],
        "note": ("مصرف از پنل بالادست خوانده می‌شود." if usage["measured"]
                 else "منبع شما آمار مصرف نمی‌دهد؛ عدد مصرف تا وقتی پنل وصل نشود تخمینی است."),
        "expires_at": alloc.expires_at.isoformat() if alloc.expires_at else None,
        "created_at": alloc.created_at.isoformat() if alloc.created_at else None,
    }


@router.post("/test/claim", status_code=201)
def claim_test(user: CurrentUser, db: DbSession):
    test_limiter.check(f"test:{user.id}")
    if db.scalar(select(TestAllocation).where(TestAllocation.user_id == user.id)):
        raise HTTPException(409, "شما قبلاً کانفیگ تست خود را گرفته‌اید؛ هر حساب فقط یک‌بار.")
    try:
        delivered = delivery.deliver_test(db, user)
    except delivery.OutOfStock as exc:
        raise HTTPException(409, "الان کانفیگ تأییدشدهٔ آزاد نداریم. چند دقیقهٔ دیگر دوباره بزنید.") from exc
    db.add(AuditLog(actor=user.username, action="test.claim", meta=delivered["mode"]))
    db.commit()
    return {"ok": True, "config_uri": delivered["uri"], "measured": delivered["measured"],
            "quota_bytes": settings.test_quota_bytes,
            "expires_at": (delivered["expires_at"].isoformat()
                           if delivered.get("expires_at") else None)}


@router.post("/test/report")
def report_usage(payload: ReportIn, user: CurrentUser, db: DbSession):
    """Client-side accounting, used only when no panel can measure the real thing."""
    alloc = db.scalar(select(TestAllocation).where(TestAllocation.user_id == user.id))
    if alloc is None:
        raise HTTPException(404, "کانفیگ تستی برای شما ثبت نشده است.")
    added = int(payload.megabytes * 1024 * 1024)
    alloc.used_bytes = min(alloc.quota_bytes, alloc.used_bytes + added)
    db.add(UsageReport(user_id=user.id, test_allocation_id=alloc.id, bytes_used=added))
    db.commit()
    return {"used_bytes": alloc.used_bytes,
            "remaining_bytes": max(0, alloc.quota_bytes - alloc.used_bytes)}


# ----------------------------------------------------------------- configs ----
@router.get("/configs")
def my_configs(user: CurrentUser, db: DbSession):
    orders = db.scalars(select(Order).where(Order.user_id == user.id,
                                            Order.status == "delivered")).all()
    items = []
    for order in orders:
        usage = None
        if order.panel_username:
            usage = delivery.usage_for(db, panel_source_id=order.panel_source_id,
                                       panel_username=order.panel_username,
                                       fallback_used=0)
        items.append({
            "reference": order.reference, "plan_code": order.plan_code, "gb": order.gb,
            "days": order.days, "config_uri": _uri_for(db, order),
            "expires_at": order.expires_at.isoformat() if order.expires_at else None,
            "quota_bytes": order.quota_bytes, "usage": usage,
            "measured": bool(order.panel_username),
        })
    return {"items": items, "count": len(items)}
