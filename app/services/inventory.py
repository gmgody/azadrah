"""Config inventory: fetch authorised sources, validate, probe, approve, retire.

Rules enforced here (matching the product promise "nothing is delivered untested"):
* only sources an owner marked `authorized` are ever read;
* a config becomes deliverable only after a real TCP handshake succeeds;
* N consecutive probe failures retire it and remove it from the inventory;
* the same URI is never counted twice (fingerprint unique).
"""
from __future__ import annotations

import base64
import binascii
import html as html_lib
import ipaddress
import json
import logging
import re
import socket
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import httpx
from sqlalchemy import func, select

from ..config import settings
from ..models import Config, Source
from ..secrets_box import open_sealed

log = logging.getLogger("azadrah.inventory")

SUPPORTED = ("vless://", "vmess://", "trojan://", "ss://", "hysteria2://", "hy2://", "tuic://")
BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "169.254.169.254"}


class State:
    """In-process view of the last cycle (exposed on /api/health)."""

    def __init__(self) -> None:
        self.last_cycle_at: datetime | None = None
        self.last_cycle_duration_ms: float = 0.0
        self.last_summary: dict = {}

    def mark(self, started: float, summary: dict) -> None:
        self.last_cycle_at = datetime.now(timezone.utc)
        self.last_cycle_duration_ms = round((time.monotonic() - started) * 1000, 1)
        self.last_summary = summary


state = State()


# ---------------------------------------------------------------- parsing ----
def _b64(text: str) -> str:
    padded = text.strip() + "=" * (-len(text.strip()) % 4)
    return base64.b64decode(padded, validate=False).decode("utf-8", "ignore")


def parse_line(line: str) -> dict | None:
    line = line.strip()
    if not line.lower().startswith(SUPPORTED):
        return None
    scheme = line.split("://", 1)[0].lower()
    host, port, remark = "", 0, ""

    try:
        if scheme == "vmess":
            payload = json.loads(_b64(line.split("://", 1)[1]))
            host = str(payload.get("add", ""))
            port = int(payload.get("port", 0) or 0)
            remark = str(payload.get("ps", ""))[:120]
        elif scheme == "ss":
            body = line.split("://", 1)[1].split("#", 1)[0]
            if "@" in body:                       # ss://b64(method:pass)@host:port
                meta, _, hostport = body.partition("@")
                netloc = hostport
            else:                                 # ss://b64(method:pass@host:port)
                netloc = _b64(base64.urlsafe_b64encode(_b64(body).encode())).split("@")[-1] \
                    if body else ""
            parsed = urllib.parse.urlsplit(f"//{netloc}")
            host, port = parsed.hostname or "", int(parsed.port or 0)
            if "#" in line:
                remark = urllib.parse.unquote(line.split("#", 1)[1])[:120]
        else:
            parsed = urllib.parse.urlsplit(line)
            host = parsed.hostname or ""
            port = int(parsed.port or 0)
            if parsed.fragment:
                remark = urllib.parse.unquote(parsed.fragment)[:120]
    except (ValueError, TypeError, binascii.Error, json.JSONDecodeError):
        return None

    if not host or not (0 < port < 65536):
        return None
    return {"uri": line, "protocol": scheme, "host": host, "port": port, "remark": remark}


_URI_RE = re.compile(r"(?:vless|vmess|trojan|ss|hysteria2|hy2|tuic)://[^\s\"'<>\\]+",
                     re.IGNORECASE)


def extract_uris(text: str) -> list[str]:
    """Pull config URIs out of anything: a plain list, a base64 blob, an HTML page
    (Telegram channel preview, a blog post) — HTML entities are decoded first."""
    decoded = html_lib.unescape(text)
    found: list[str] = []
    seen: set[str] = set()
    for match in _URI_RE.findall(decoded):
        uri = match.strip().rstrip(").,;")
        if uri not in seen:
            seen.add(uri)
            found.append(uri)
    return found


def host_allowed(host: str) -> tuple[bool, str]:
    lowered = host.lower().strip("[]")
    if not lowered or lowered in BLOCKED_HOSTS:
        return False, "هاست نامعتبر"
    try:
        ip = ipaddress.ip_address(lowered)
    except ValueError:
        return True, ""                       # a DNS name; resolved during the probe
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        return False, "آدرس داخلی/رزرو‌شده"
    return True, ""


# ------------------------------------------------------------------ probe ----
def probe(host: str, port: int, attempts: int | None = None,
          timeout: float | None = None) -> tuple[bool, float]:
    attempts = attempts or settings.probe_attempts
    timeout = timeout or settings.probe_timeout
    best = 0.0
    for _ in range(max(1, attempts)):
        started = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout):
                latency = (time.perf_counter() - started) * 1000
                best = latency if best == 0 else min(best, latency)
                return True, round(best, 1)
        except OSError:
            continue
    return False, 0.0


# ------------------------------------------------------------------ fetch ----
DEMO_HOSTS = (("1.1.1.1", 443), ("9.9.9.9", 443), ("example.com", 443), ("github.com", 443),
              ("cloudflare.com", 443), ("wikipedia.org", 443), ("8.8.8.8", 443),
              ("mozilla.org", 443))


def demo_entries() -> list[dict]:
    """Self-owned sample lines for the public probe. Never sellable, never delivered."""
    return [{"uri": f"vless://00000000-0000-4000-8000-0000000000{index:02d}@{host}:{port}"
                    f"?security=tls&sni={host}&type=ws&path=%2Fsample#نمونه-{host}",
             "protocol": "vless", "host": host, "port": port, "remark": f"نمونه-{host}"}
            for index, (host, port) in enumerate(DEMO_HOSTS)]


def fetch_source(source: Source, limit: int | None = None) -> tuple[list[dict], str]:
    """Read one source. `limit` caps how many entries we take in one cycle."""
    if source.kind == "demo":
        return demo_entries(), ""
    limit = limit or settings.max_configs_per_source
    try:
        with httpx.Client(timeout=settings.fetch_timeout, follow_redirects=True,
                          max_redirects=3) as client:
            res = client.get(source.url, headers={"user-agent": "Azadrah/1.0"})
    except httpx.HTTPError as exc:
        return [], f"عدم دسترسی: {type(exc).__name__}"
    if res.status_code != 200:
        return [], f"HTTP {res.status_code}"
    raw = res.content[: settings.max_fetch_bytes]
    text = raw.decode("utf-8", "ignore")
    if not any(scheme in text.lower() for scheme in SUPPORTED):
        try:
            text = _b64(text)
        except (binascii.Error, ValueError):
            return [], "محتوای منبع قابل خواندن نبود"
    found: list[dict] = []
    seen: set[str] = set()
    for uri in extract_uris(text):
        parsed = parse_line(uri)
        if parsed and parsed["uri"] not in seen:
            seen.add(parsed["uri"])
            found.append(parsed)
            if len(found) >= limit:
                break
    return found, "" if found else "هیچ کانفیگ معتبری در منبع نبود"


# ------------------------------------------------------------------ store ----
def upsert_configs(db, source: Source, entries: list[dict], truncated: bool = False) -> dict:
    counts = {"new": 0, "known": 0, "rejected": 0, "approved": 0, "retired": 0}
    fingerprints = set()
    total = int(db.scalar(select(func.count()).select_from(Config)) or 0)
    room = max(0, settings.max_inventory - total)
    for entry in entries:
        allowed, reason = host_allowed(entry["host"])
        fingerprint = _fingerprint(entry["uri"])
        fingerprints.add(fingerprint)
        row = db.scalar(select(Config).where(Config.fingerprint == fingerprint))
        if row is None and room <= 0:
            counts["skipped_full"] = counts.get("skipped_full", 0) + 1
            continue
        if row is None:
            room -= 1
            row = Config(source_id=source.id, uri=entry["uri"], fingerprint=fingerprint,
                         protocol=entry["protocol"], host=entry["host"], port=entry["port"],
                         remark=entry["remark"], status="rejected" if not allowed else "pending",
                         reject_reason=reason, in_inventory=allowed)
            db.add(row)
            db.flush()
            counts["new"] += 1
        else:
            row.in_inventory = allowed
            if not allowed:
                row.status, row.sellable, row.reject_reason = "rejected", False, reason
                counts["rejected"] += 1
            counts["known"] += 1

    # probe what is in the inventory and not already handed to a buyer; at most
    # `probe_batch` per cycle, least-recently-checked first, so a list of
    # thousands re-validates itself continuously without blocking a cycle
    candidates = db.scalars(select(Config)
                            .where(Config.source_id == source.id,
                                   Config.in_inventory.is_(True),
                                   Config.assigned_user_id.is_(None),
                                   Config.status != "rejected")
                            .order_by(Config.last_checked_at.asc().nullsfirst(), Config.id)
                            .limit(settings.probe_batch)).all()
    with ThreadPoolExecutor(max_workers=settings.probe_workers) as pool:
        futures = {pool.submit(probe, row.host, row.port): row for row in candidates}
        for future, row in futures.items():
            ok, latency = future.result()
            row.probe_count += 1
            row.last_checked_at = datetime.now(timezone.utc)
            if ok:
                row.successes += 1
                row.strikes = 0
                row.latency_ms = latency
                row.last_ok_at = row.last_checked_at
                row.status = "approved"
                # a demo feed is measured like any other source but never sold
                row.sellable = not _is_demo(db, row.source_id)
                counts["approved"] += 1
            else:
                row.strikes += 1
                if row.strikes >= settings.failure_threshold:
                    row.status = "retired"
                    row.sellable = False
                    row.in_inventory = False
                    counts["retired"] += 1
                else:
                    row.sellable = False

    # anything that dropped out of the source's list is no longer ours to sell —
    # but only when we read the whole list this cycle, never on a capped read
    if fingerprints and not truncated:
        for row in db.scalars(select(Config).where(Config.source_id == source.id,
                                                   Config.assigned_user_id.is_(None))).all():
            if row.fingerprint not in fingerprints and row.in_inventory:
                row.in_inventory = False
                row.sellable = False
                row.status = "retired"
                counts["retired"] += 1
    return counts


def _is_demo(db, source_id: int) -> bool:
    source = db.get(Source, source_id)
    return bool(source and source.demo)


def _fingerprint(uri: str) -> str:
    import hashlib
    return hashlib.sha256(uri.strip().encode()).hexdigest()


def prune(db) -> int:
    """Make room at the inventory cap by deleting dead rows nobody owns.

    Retired/rejected rows are history: they keep no buyer, hold no config, and
    would otherwise freeze the inventory at the cap forever.
    """
    total = int(db.scalar(select(func.count()).select_from(Config)) or 0)
    if total < settings.max_inventory:
        return 0
    doomed = db.scalars(select(Config).where(Config.status.in_(("retired", "rejected")),
                                             Config.assigned_user_id.is_(None))
                        .limit(max(500, total - settings.max_inventory + 500))).all()
    for row in doomed:
        db.delete(row)
    if doomed:
        db.flush()
        log.info("pruned %s dead configs to stay under the %s cap", len(doomed),
                 settings.max_inventory)
    return len(doomed)


def refresh_all(db) -> dict:
    started = time.monotonic()
    summary = {"sources": 0, "skipped": 0, "errors": [], "new": 0, "approved": 0, "retired": 0,
               "rotation": settings.sources_per_cycle}
    # rotate: the least recently read sources go first, so hundreds of sources are
    # all refreshed continuously instead of a fixed handful starving the rest
    sources = db.scalars(select(Source).where(Source.enabled.is_(True))
                         .order_by(Source.last_fetch_at.asc().nullsfirst(), Source.id)
                         .limit(settings.sources_per_cycle)).all()
    for source in sources:
        if settings.require_authorized_sources and not source.authorized:
            summary["skipped"] += 1
            continue
        if source.kind == "marzban":
            # a panel is provisioned per order; nothing to pool in advance
            summary["sources"] += 1
            source.last_fetch_at = datetime.now(timezone.utc)
            source.last_error = "" if open_sealed(source.token_enc) else "توکن پنل تنظیم نشده"
            continue
        cap = settings.max_configs_per_source
        entries, error = fetch_source(source, limit=cap)
        truncated = len(entries) >= cap
        source.last_fetch_at = datetime.now(timezone.utc)
        source.last_error = error[:300]
        source.failures = source.failures + 1 if error else 0
        if error:
            summary["errors"].append(f"{source.name}: {error}")
            if source.failures >= settings.failure_threshold:
                source.enabled = False
                summary["errors"].append(f"{source.name}: پس از {source.failures} خطای پی‌درپی غیرفعال شد")
            continue
        summary["sources"] += 1
        counts = upsert_configs(db, source, entries, truncated=truncated)
        for key in ("new", "approved", "retired"):
            summary[key] += counts[key]
    summary["pruned"] = prune(db)
    state.mark(started, summary)
    return summary


# ------------------------------------------------------------------- read ----
def stats(db) -> dict:
    def one(*where) -> int:
        stmt = select(func.count()).select_from(Config)
        for condition in where:
            stmt = stmt.where(condition)
        return int(db.scalar(stmt) or 0)

    return {
        "total": one(),
        "approved": one(Config.status == "approved"),
        "available": one(Config.status == "approved", Config.sellable.is_(True),
                         Config.assigned_user_id.is_(None)),
        "delivered": one(Config.assigned_user_id.isnot(None)),
        "rejected": one(Config.status == "rejected"),
        "retired": one(Config.status == "retired"),
        "sellable": one(Config.status == "approved", Config.sellable.is_(True),
                        Config.assigned_user_id.is_(None)),
        "demo": one(Config.status == "approved", Config.sellable.is_(False)),
    }


def pick_available(db) -> Config | None:
    """Best approved, sellable, unassigned config from a real (non-demo) source."""
    return db.scalars(select(Config)
                      .join(Source, Source.id == Config.source_id)
                      .where(Config.status == "approved", Config.sellable.is_(True),
                             Config.in_inventory.is_(True), Config.assigned_user_id.is_(None),
                             Source.demo.is_(False), Source.authorized.is_(True))
                      .order_by(Config.latency_ms.asc())
                      .limit(1)).first()
