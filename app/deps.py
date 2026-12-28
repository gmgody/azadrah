"""Shared dependencies: session lookup, owner key, and small rate limiters."""
from __future__ import annotations

import hmac
import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import User
from .security import read_token

DbSession = Annotated[Session, Depends(get_db)]
SESSION_COOKIE = "azd_session"
DEVICE_COOKIE = "azd_device"


def current_user(db: DbSession, request: Request,
                 azd_session: Annotated[str | None, Cookie()] = None) -> User:
    token = azd_session or ""
    if not token:
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            token = header[7:].strip()
    user_id = read_token(token) if token else None
    if user_id is None:
        raise HTTPException(401, "برای ادامه باید وارد حساب خود شوید.")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(401, "حساب یافت نشد؛ دوباره وارد شوید.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def owner_guard(x_owner_key: Annotated[str | None, Header()] = None) -> bool:
    if not settings.owner_key:
        raise HTTPException(404, "کنسول مالک روی این نصب فعال نیست.")
    if not x_owner_key or not hmac.compare_digest(x_owner_key, settings.owner_key):
        raise HTTPException(401, "کلید مالک معتبر نیست.")
    return True


OwnerAuth = Annotated[bool, Depends(owner_guard)]


class Limiter:
    """Fixed-window counter per key, in process (single-worker deployment)."""

    def __init__(self, limit: int, window_seconds: int = 3600):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.time()
        bucket = self._hits[key]
        while bucket and now - bucket[0] > self.window:
            bucket.popleft()
        if len(bucket) >= self.limit:
            raise HTTPException(429, "تعداد تلاش‌ها بیش از حد مجاز است؛ کمی بعد دوباره امتحان کنید.")
        bucket.append(now)

    def reset(self) -> None:
        self._hits.clear()


register_limiter = Limiter(5, 3600)
login_limiter = Limiter(15, 900)
code_limiter = Limiter(settings.code_attempt_limit, 3600)
test_limiter = Limiter(5, 3600)
