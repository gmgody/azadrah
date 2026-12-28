"""Password hashing, session tokens and the single-account fingerprint helpers."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import unicodedata
from typing import Final

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from .config import settings

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
SESSION_TTL: Final[int] = 14 * 24 * 3600


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str, password: str) -> bool:
    try:
        return _hasher.verify(stored, password)
    except VerifyMismatchError:
        return False
    except Exception:                        # noqa: BLE001 - corrupt hash must not 500
        return False


def needs_rehash(stored: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored)
    except Exception:                        # noqa: BLE001
        return False


def normalize_username(raw: str) -> str:
    """Persian users type Persian/Arabic digits and ZWNJ; fold them consistently."""
    text = unicodedata.normalize("NFKC", raw).strip().lower()
    text = text.replace("\u200c", "").replace("\u200f", "").replace("\u200e", "")
    return text


def _sign(payload: str) -> str:
    return hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()[:40]


def make_token(user_id: int, ttl: int = SESSION_TTL) -> str:
    payload = f"{user_id}.{int(time.time()) + ttl}"
    return f"{payload}.{_sign(payload)}"


def read_token(token: str) -> int | None:
    try:
        uid, exp, sig = token.split(".")
        payload = f"{uid}.{exp}"
        if not hmac.compare_digest(sig, _sign(payload)):
            return None
        if int(exp) < time.time():
            return None
        return int(uid)
    except Exception:                        # noqa: BLE001
        return None


def new_device_id() -> str:
    return secrets.token_hex(16)


def hash_device(device_id: str, fingerprint: str = "") -> str:
    """A stable, non-reversible device identity (cookie id + browser fingerprint)."""
    material = f"{device_id}|{fingerprint}".encode()
    return hmac.new(settings.secret_key.encode(), material, hashlib.sha256).hexdigest()


def hash_fingerprint(fingerprint: str) -> str:
    if not fingerprint:
        return ""
    return hmac.new(settings.secret_key.encode(), fingerprint.encode(), hashlib.sha256).hexdigest()


def code_hash(code: str) -> str:
    digits = "".join(ch for ch in code if ch.isdigit())
    return hmac.new(settings.secret_key.encode(), f"code:{digits}".encode(), hashlib.sha256).hexdigest()


def client_ip(request) -> str:               # noqa: ANN001
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd and request.client and request.client.host in {"127.0.0.1", "::1"}:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else ""
