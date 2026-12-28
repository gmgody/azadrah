"""At-rest encryption for panel tokens and AI keys (Fernet, key derived from the app secret)."""
from __future__ import annotations

import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken

from .config import settings

log = logging.getLogger("azadrah.secrets")
PREFIX = "enc:v1:"


def _fernet() -> Fernet:
    digest = hashlib.sha256(f"azadrah:{settings.secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def seal(plain: str) -> str:
    if not plain:
        return ""
    token = _fernet().encrypt(plain.encode()).decode()
    return PREFIX + token


def open_sealed(value: str) -> str:
    if not value:
        return ""
    if not value.startswith(PREFIX):
        return value                       # legacy plaintext row
    try:
        return _fernet().decrypt(value[len(PREFIX):].encode()).decode()
    except (InvalidToken, ValueError):
        log.warning("cannot decrypt sealed value (key changed?)")
        return ""
