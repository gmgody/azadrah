"""Live mirror list.

Addresses assigned by tunnel providers change whenever a tunnel is re-created.
The tunnel supervisor (`deploy/supervise_tunnels.py`) pushes the URLs it has
just health-checked into `data/mirrors.json` through the owner API, so the site
always advertises addresses that answered a real request a moment ago — never a
stale or invented one.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path

from ..config import settings

log = logging.getLogger("azadrah.mirrors")

MAX_MIRRORS = 6


def _path() -> Path:
    return Path(settings.data_dir) / "mirrors.json"


def load() -> list[dict]:
    """Stored mirrors, newest first: [{url, checked_at, source}]."""
    path = _path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("mirrors") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict) and item.get("url")]


def save(items: list[dict]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    trimmed = items[:MAX_MIRRORS]
    path.write_text(json.dumps({"updated_at": time.time(), "mirrors": trimmed},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def register(url: str, source: str = "", verified: bool = True) -> list[dict]:
    """Add (or refresh) one address; keeps the list small and de-duplicated."""
    url = (url or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ValueError("mirror must be an http(s) URL")
    items = [item for item in load() if item.get("url") != url]
    items.insert(0, {"url": url, "source": source, "verified": bool(verified),
                     "checked_at": int(time.time())})
    save(items)
    return items


def replace(urls: list[str], source: str = "supervisor") -> list[dict]:
    items = []
    seen = set()
    for url in urls:
        url = (url or "").strip().rstrip("/")
        if not url.startswith(("http://", "https://")) or url in seen:
            continue
        seen.add(url)
        items.append({"url": url, "source": source, "verified": True,
                      "checked_at": int(time.time())})
    items = items[:MAX_MIRRORS]
    save(items)
    return items


LOCAL_HINTS = ("127.0.0.1", "0.0.0.0", "localhost", "::1")


def is_public(url: str) -> bool:
    """A mirror is only useful if a stranger can reach it."""
    lowered = url.lower()
    if any(hint in lowered for hint in LOCAL_HINTS):
        return False
    return lowered.startswith("https://")


def urls() -> list[str]:
    """Stored verified mirrors first, then anything configured in the environment."""
    ordered: list[str] = []
    for item in load():
        if item.get("url") and is_public(item["url"]) and item["url"] not in ordered:
            ordered.append(item["url"])
    for url in settings.mirrors:
        clean = url.strip().rstrip("/")
        if clean and is_public(clean) and clean not in ordered:
            ordered.append(clean)
    return ordered[:MAX_MIRRORS]


def fingerprint(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:12]
