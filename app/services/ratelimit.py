"""A small, dependency-free rate limiter.

The shop is a target for credential stuffing and for scripts hammering the order
endpoint, so the cheap endpoints get a fixed-window budget per client address.
It is deliberately in-memory: one process, one node, no Redis to babysit.
"""
from __future__ import annotations

import os
import threading
import time

# path prefix -> (requests allowed, window seconds)
BUDGETS: tuple[tuple[str, int, int], ...] = (
    ("/api/auth/login", 12, 60),
    ("/api/auth/register", 6, 300),
    ("/api/auth", 30, 60),
    ("/api/orders", 40, 60),
    ("/api/ai", 60, 60),
    ("/api/owner", 240, 60),
    ("/api", 240, 60),
)

_lock = threading.Lock()
_hits: dict[tuple[str, str], tuple[float, int]] = {}
SWEEP_EVERY = 600
_last_sweep = time.time()


def _budget(path: str) -> tuple[str, int, int] | None:
    for prefix, limit, window in BUDGETS:
        if path.startswith(prefix):
            return prefix, limit, window
    return None


def check(path: str, client: str, method: str = "GET") -> tuple[bool, int]:
    """Return (allowed, retry_after_seconds). Writes cost more than reads."""
    global _last_sweep
    if os.getenv("AZD_RATE_LIMIT", "1") == "0":
        return True, 0
    rule = _budget(path)
    if rule is None or method in {"GET", "HEAD", "OPTIONS"} and not path.startswith("/api/ai"):
        return True, 0
    prefix, limit, window = rule
    now = time.time()
    key = (client, prefix)
    with _lock:
        if now - _last_sweep > SWEEP_EVERY:
            for stale in [k for k, (start, _) in _hits.items() if now - start > 3600]:
                _hits.pop(stale, None)
            _last_sweep = now
        start, count = _hits.get(key, (now, 0))
        if now - start >= window:
            start, count = now, 0
        count += 1
        _hits[key] = (start, count)
    if count > limit:
        return False, max(1, int(window - (now - start)))
    return True, 0


def reset() -> None:
    with _lock:
        _hits.clear()
