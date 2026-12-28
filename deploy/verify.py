#!/usr/bin/env python3
"""Acceptance run against a live deployment: python deploy/verify.py --base URL

Checks the things the product promises. Anything that needs stock the operator
has not supplied yet is reported as SKIP/expected instead of being faked.
Exit 0 only when every required check passes.
"""
from __future__ import annotations

import argparse
import gzip
import http.client
import json
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

REPORT = Path(__file__).resolve().parent / "verification.json"
results: list[dict] = []
_resolved: dict[str, str] = {}


def record(name: str, ok: bool | None, detail: str = "", required: bool = True) -> None:
    status = "PASS" if ok else ("SKIP" if ok is None else "FAIL")
    results.append({"check": name, "status": status, "detail": detail, "required": required})
    print(f"  [{status:4}] {name}" + (f" — {detail}" if detail else ""))


def resolve(host: str) -> str:
    if host in _resolved:
        return _resolved[host]
    last: Exception | None = None
    for _ in range(8):
        try:
            ip = socket.getaddrinfo(host, 443, socket.AF_INET)[0][4][0]
            _resolved[host] = ip
            return ip
        except OSError as exc:
            last = exc
            time.sleep(1)
    raise last  # type: ignore[misc]


class PinnedConnection(http.client.HTTPSConnection):
    def __init__(self, host, ip, **kw):
        super().__init__(host, **kw)
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class PinnedHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        host = req.host.split(":")[0]
        return self.do_open(lambda h, **kw: PinnedConnection(h, resolve(host), **kw), req)


_opener = urllib.request.build_opener(PinnedHandler())
cookie_jar: str = ""


def call(base: str, method: str, path: str, body=None, timeout: float = 30.0,
         extra_headers: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method=method)
    req.add_header("content-type", "application/json")
    req.add_header("accept-encoding", "gzip")
    if cookie_jar:
        req.add_header("cookie", cookie_jar)
    for key, value in (extra_headers or {}).items():
        req.add_header(key, value)
    last: Exception | None = None
    for attempt in range(4):
        try:
            return _send(req, timeout)
        except (urllib.error.URLError, OSError) as exc:
            last = exc
            if attempt < 3:
                time.sleep(1 + attempt)
    raise last  # type: ignore[misc]


def _decode(raw: bytes, headers) -> object:
    if (headers.get("content-encoding") or "").lower() == "gzip":
        raw = gzip.decompress(raw)
    if raw and "json" in (headers.get("content-type") or ""):
        try:
            return json.loads(raw)
        except ValueError:
            return raw
    return raw


def _send(req, timeout):
    global cookie_jar
    try:
        with _opener.open(req, timeout=timeout) as res:
            cookies = res.headers.get_all("set-cookie") or []
            fresh = "; ".join(c.split(";", 1)[0] for c in cookies)
            if fresh:
                cookie_jar = (cookie_jar + "; " + fresh).strip("; ") if cookie_jar else fresh
            return res.status, _decode(res.read(), res.headers), dict(res.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, _decode(exc.read(), exc.headers), dict(exc.headers)


def check_tls(base: str) -> None:
    parts = urllib.parse.urlsplit(base)
    if parts.scheme != "https":
        record("tls", None, "http base URL", required=False)
        return
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((parts.hostname, parts.port or 443), timeout=15) as sock:
            with ctx.wrap_socket(sock, server_hostname=parts.hostname) as tls:
                cert = tls.getpeercert()
        days = int((ssl.cert_time_to_seconds(cert["notAfter"]) - time.time()) / 86400)
        record("tls", days > 0, f"valid certificate, {days} days left")
    except Exception as exc:                     # noqa: BLE001
        record("tls", False, f"{type(exc).__name__}: {exc}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--owner-key", default="")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    print(f"Verifying {base}\n")

    status, html, headers = call(base, "GET", "/")
    shell = html.decode("utf-8", "ignore") if isinstance(html, bytes) else str(html)
    record("website-loads", status == 200 and "آزادراه" in shell, f"HTTP {status}")
    csp = headers.get("content-security-policy") or headers.get("Content-Security-Policy") or ""
    record("security-headers", "script-src 'self'" in csp,
           f"csp={'present' if csp else 'missing'}, nosniff="
           f"{'yes' if headers.get('x-content-type-options') == 'nosniff' else 'no'}")

    status, boot, _ = call(base, "GET", "/api/bootstrap")
    payment = boot.get("payment", {}) if isinstance(boot, dict) else {}
    record("payment-instructions", payment.get("card_number") == "6037991928521081"
           and payment.get("eitaa_id") == "Tp11zz",
           f"card={payment.get('card_number')} eitaa=@{payment.get('eitaa_id')}")
    record("test-quota-50mb", boot.get("test_quota_mb") == 50.0,
           f"{boot.get('test_quota_mb')} MB per account")

    status, plans, _ = call(base, "GET", "/api/plans")
    grid = plans.get("plans", []) if isinstance(plans, dict) else []
    anchor = [p for p in grid if p["gb"] == 2 and p["days"] == 1]
    record("price-grid", status == 200 and len(grid) == 28,
           f"{len(grid)} plans, volumes 2–100 GB × 1–30 days")
    record("price-anchor", bool(anchor) and anchor[0]["price_toman"] == 500_000,
           f"2 GB / 1 day = {anchor[0]['price_toman']:,} toman" if anchor else "missing")

    status, health, _ = call(base, "GET", "/api/health")
    record("backend-health", status == 200 and health.get("status") == "ok",
           f"HTTP {status}, status={health.get('status')}")
    record("database", health.get("database") == "up", f"database={health.get('database')}")
    engine = health.get("engine", {})
    record("config-engine", bool(engine.get("last_cycle_at")),
           f"cycles every {engine.get('interval_seconds')}s, last={engine.get('last_cycle_at')}")
    inv = health.get("inventory", {})
    record("inventory-pipeline", inv.get("approved", 0) > 0 and inv.get("sellable", 0) > 0,
           f"approved={inv.get('approved')} (probed), sellable={inv.get('sellable')}, "
           f"demo={inv.get('demo')}")

    fingerprint = "verify-" + uuid.uuid4().hex[:12]
    username = "verify" + uuid.uuid4().hex[:6]
    status, reg, _ = call(base, "POST", "/api/auth/register",
                          {"username": username, "password": "VerifyPass123",
                           "fingerprint": fingerprint})
    record("register-without-email-or-phone", status == 201, f"HTTP {status}, user={username}")
    status, again, _ = call(base, "POST", "/api/auth/register",
                            {"username": username + "x", "password": "VerifyPass123",
                             "fingerprint": fingerprint})
    record("one-account-per-person", status == 409, f"second signup HTTP {status}")
    status, me, _ = call(base, "GET", "/api/auth/me")
    record("session", status == 200 and me.get("user", {}).get("username") == username, f"HTTP {status}")

    status, test, _ = call(base, "GET", "/api/test")
    record("test-slot-configuration", status == 200 and test.get("quota_bytes") == 50 * 1024 * 1024,
           f"quota={test.get('quota_mb')} MB, claimed={test.get('claimed')}")
    status, claim, _ = call(base, "POST", "/api/test/claim")
    uri = (claim or {}).get("config_uri") or ""
    looks_real = uri.split("://", 1)[0] in ("vless", "vmess", "trojan", "ss", "hysteria2", "hy2", "tuic")
    if status == 201 and looks_real:
        record("test-slot-delivery", True,
               f"real 50 MB config delivered ({uri.split('://')[0]}://…), "
               f"measured={claim.get('measured')}")
    elif status == 409:
        record("test-slot-delivery", None,
               "no sellable stock right now — the API refuses instead of inventing a config")
    else:
        record("test-slot-delivery", False, f"HTTP {status}, uri={'yes' if uri else 'no'}")

    status, order, _ = call(base, "POST", "/api/orders", {"plan_code": "G10D30"})
    pay = order.get("payment", {}) if isinstance(order, dict) else {}
    record("order-created", status == 201 and bool(pay.get("amount_toman")),
           f"ref={order.get('order', {}).get('reference')} amount={pay.get('amount_toman')}")
    reference = (order.get("order") or {}).get("reference", "")
    status, bad, _ = call(base, "POST", f"/api/orders/{reference}/redeem", {"code": "12345678901"})
    record("code-validation", status == 422, f"bogus code rejected with HTTP {status}")

    status, ai_status, _ = call(base, "GET", "/api/ai/status")
    record("ai-catalogue", status == 200 and ai_status.get("registered_providers", 0) >= 20,
           f"{ai_status.get('registered_providers')} providers, configured="
           f"{len(ai_status.get('configured_providers', []))}")
    status, chat, _ = call(base, "POST", "/api/ai/chat", {"message": "سلام"}, timeout=60)
    if status == 200:
        record("ai-chat", True, f"answered by {chat.get('provider')}")
    elif status == 503:
        record("ai-chat", None,
               "no key configured — honest 503 instead of a fake answer "
               f"({(chat.get('detail') or {}).get('error', '')[:40]})")
    else:
        record("ai-chat", False, f"HTTP {status}")

    status, mirrors, _ = call(base, "GET", "/api/mirrors")
    record("access-page", status == 200 and "اینترنت ملی" in (mirrors.get("limits") or ""),
           "mirrors + explicit limits statement")
    advertised = [m for m in (mirrors.get("mirrors") or []) if m.startswith("https://")]
    record("public-mirror-advertised", bool(advertised),
           f"{len(advertised)} https mirror(s): " + ", ".join(m.split("//")[1] for m in advertised),
           required=False)
    if advertised:
        codes = []
        for url in advertised:
            try:
                with urllib.request.urlopen(url + "/api/health", timeout=20) as response:
                    codes.append(response.status)
            except (urllib.error.URLError, OSError):
                codes.append(0)
        record("public-mirror-reachable", all(code == 200 for code in codes),
               f"HTTP {codes} for {len(advertised)} advertised mirror(s)", required=False)
    try:
        with urllib.request.urlopen("https://azadrah.deed.page/", timeout=25) as response:
            portal = response.read(200_000).decode("utf-8", "ignore")
        live_here = [m for m in advertised if m.split("//")[1] in portal]
        record("permanent-portal", response.status == 200 and "6037991928521081" in portal,
               f"https://azadrah.deed.page/ HTTP {response.status}, "
               f"{len(live_here)} live address(es) listed", required=False)
    except (urllib.error.URLError, OSError) as exc:
        record("permanent-portal", False, f"unreachable: {type(exc).__name__}", required=False)

    status, _, _ = call(base, "GET", "/api/owner/stats")
    record("owner-console-protected", status in (401, 404), f"without key: HTTP {status}")
    if args.owner_key and reference:
        status, issued, _ = call(base, "POST", f"/api/owner/orders/{reference}/code",
                                 extra_headers={"X-Owner-Key": args.owner_key})
        code = (issued or {}).get("code", "")
        record("owner-issues-11-digit-code", status == 200 and len(code) == 11 and code.isdigit(),
               f"code={code[:2]}…{code[-2:]} ({len(code)} digits)")
        status, done, _ = call(base, "POST", f"/api/orders/{reference}/redeem", {"code": code})
        delivered_uri = (done or {}).get("config_uri") or ""
        record("paid-order-delivered", status == 200 and "://" in delivered_uri,
               f"order {reference} delivered a real config ({delivered_uri.split('://')[0]}://…) "
               f"quota={((done or {}).get('quota_bytes') or 0) // 1024 ** 3} GiB")
        status, _, _ = call(base, "POST", f"/api/orders/{reference}/redeem", {"code": code})
        record("code-single-use", status == 409, f"second redemption HTTP {status}")

    if args.owner_key:
        status, stats, _ = call(base, "GET", "/api/owner/stats",
                                extra_headers={"X-Owner-Key": args.owner_key})
        record("owner-console-works", status == 200 and "inventory" in stats,
               f"HTTP {status}, users={stats.get('users')}" if status == 200 else f"HTTP {status}")

    first = call(base, "GET", "/api/health")[1].get("engine", {}).get("last_cycle_at")
    wait = min(int(engine.get("interval_seconds") or 60) + 8, 80)
    print(f"  ... waiting {wait}s for a discovery cycle")
    time.sleep(wait)
    second = call(base, "GET", "/api/health")[1].get("engine", {}).get("last_cycle_at")
    record("engine-cycles-live", bool(second) and second != first, f"{first} -> {second}")

    check_tls(base)

    failed = [r for r in results if r["status"] == "FAIL" and r["required"]]
    skipped = [r["check"] for r in results if r["status"] == "SKIP"]
    REPORT.write_text(json.dumps({"base": base,
                                  "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                  "results": results, "skipped": skipped}, ensure_ascii=False,
                                 indent=2), encoding="utf-8")
    print(f"\n{len(results) - len(failed) - len(skipped)}/{len(results) - len(skipped)} required checks "
          f"passed ({len(skipped)} skipped)")
    print("report:", REPORT)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
