"""Username + password only. One account per person, enforced by device identity."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..config import settings
from ..deps import DEVICE_COOKIE, SESSION_COOKIE, CurrentUser, DbSession, login_limiter, register_limiter
from ..models import Order, TestAllocation, User
from ..security import (client_ip, hash_device, hash_fingerprint, hash_password, make_token,
                        needs_rehash, new_device_id, normalize_username, verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])
USERNAME_RE = re.compile(r"^[a-z0-9_.\u0600-\u06ff]{3,24}$")


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=24)
    password: str = Field(min_length=8, max_length=128)
    fingerprint: str = Field(default="", max_length=200)


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=24)
    password: str = Field(min_length=1, max_length=128)
    fingerprint: str = Field(default="", max_length=200)


def profile(user: User) -> dict:
    return {"id": user.id, "username": user.username,
            "created_at": user.created_at.isoformat() if user.created_at else None,
            "ai_remaining": max(0, settings.ai_daily_limit - (user.ai_count or 0)),
            "is_owner": bool(user.is_owner)}


def _set_session(response: Response, user: User) -> str:
    token = make_token(user.id)
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax",
                        secure=settings.cookie_secure, max_age=14 * 24 * 3600, path="/")
    return token


def _device(request: Request, response: Response) -> str:
    existing = request.cookies.get(DEVICE_COOKIE, "")
    if existing:
        return existing
    fresh = new_device_id()
    response.set_cookie(DEVICE_COOKIE, fresh, httponly=True, samesite="lax",
                        secure=settings.cookie_secure, max_age=2 * 365 * 24 * 3600, path="/")
    return fresh


@router.post("/register", status_code=201)
def register(payload: RegisterIn, request: Request, response: Response, db: DbSession):
    if not settings.registration_open:
        raise HTTPException(403, "ثبت‌نام فعلاً بسته است.")
    username = normalize_username(payload.username)
    if not USERNAME_RE.match(username):
        raise HTTPException(422, "نام کاربری باید ۳ تا ۲۴ کاراکتر و بدون فاصله باشد "
                                 "(حروف فارسی/انگلیسی، عدد، نقطه و زیرخط مجاز است).")

    device_id = _device(request, response)
    device_hash = hash_device(device_id, payload.fingerprint)
    fingerprint_hash = hash_fingerprint(payload.fingerprint)

    if db.scalar(select(User).where(User.device_hash == device_hash)):
        raise HTTPException(409, "این دستگاه قبلاً حساب ساخته است. با همان حساب وارد شوید؛ "
                                 "برای هر نفر فقط یک حساب مجاز است.")
    if fingerprint_hash and db.scalar(select(User).where(User.fingerprint_hash == fingerprint_hash)):
        raise HTTPException(409, "از این مرورگر قبلاً ثبت‌نام شده است. با همان حساب وارد شوید.")
    if db.scalar(select(User).where(User.username_lower == username)):
        raise HTTPException(409, "این نام کاربری قبلاً گرفته شده است؛ نام دیگری انتخاب کنید.")

    register_limiter.check(client_ip(request) or "anon")
    user = User(username=username, username_lower=username,
                password_hash=hash_password(payload.password),
                device_hash=device_hash, fingerprint_hash=fingerprint_hash or None,
                signup_ip=client_ip(request))
    db.add(user)
    db.commit()
    token = _set_session(response, user)
    return {"user": profile(user), "token": token,
            "note": "این تنها حساب شما روی این سرویس است. نام کاربری و رمز را جایی امن نگه دارید."}


@router.post("/login")
def login(payload: LoginIn, request: Request, response: Response, db: DbSession):
    username = normalize_username(payload.username)
    login_limiter.check(username or "empty")
    user = db.scalar(select(User).where(User.username_lower == username))
    if user is None or not verify_password(user.password_hash, payload.password):
        raise HTTPException(401, "نام کاربری یا رمز اشتباه است.")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)
    device_id = _device(request, response)
    if not user.device_hash:
        user.device_hash = hash_device(device_id, payload.fingerprint)
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    token = _set_session(response, user)
    return {"user": profile(user), "token": token}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: CurrentUser, db: DbSession):
    from sqlalchemy import func, select as sel
    orders = int(db.scalar(sel(func.count()).select_from(Order).where(Order.user_id == user.id)) or 0)
    has_test = db.scalar(select(TestAllocation).where(TestAllocation.user_id == user.id)) is not None
    return {"user": profile(user), "orders": orders, "has_test_slot": has_test}


@router.get("/device")
def device_state(request: Request, db: DbSession, fingerprint: str = ""):
    """Does this browser already own an account? Drives the login/signup choice."""
    device_id = request.cookies.get(DEVICE_COOKIE, "")
    if device_id:
        user = db.scalar(select(User).where(User.device_hash == hash_device(device_id, fingerprint)))
        if user:
            return {"has_account": True, "username": user.username,
                    "hint": "خوش برگشتید — با همان حساب وارد شوید."}
    fp = hash_fingerprint(fingerprint)
    if fp:
        user = db.scalar(select(User).where(User.fingerprint_hash == fp))
        if user:
            return {"has_account": True, "username": user.username,
                    "hint": "این مرورگر قبلاً حساب ساخته است — یک حساب برای هر نفر."}
    return {"has_account": False, "hint": "اولین ورود: فقط یک نام کاربری و رمز انتخاب کنید (بدون ایمیل و شماره)."}


@router.get("/device-cookie")
def ensure_device(request: Request, response: Response,
                  fingerprint: Annotated[str, ""] = ""):
    _device(request, response)
    return {"ok": True}
