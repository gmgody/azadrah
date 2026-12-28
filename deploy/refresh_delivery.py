#!/usr/bin/env python3
"""Refresh the serverless delivery files inside GitHub Actions.

No server, no database, no tunnel: the workflow fetches public config lists,
probes them over raw TCP, keeps the ones that answer, decrypts the owner's code
list (a repository secret) and rewrites `docs/deliver/*.json`. GitHub Pages then
publishes the result, so the shop keeps delivering real configs for ever.

    AZD_CODES_KEY=… python deploy/refresh_delivery.py
"""
from __future__ import annotations

import argparse
import asyncio
import time
import base64
import hashlib
import json
import os
import pathlib
import re
import sys
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

ITERATIONS = 60000
SALT_PREFIX = b"azadrah-v1:"
CODES_FILE = ROOT / "private" / "codes.enc"

URI_RE = re.compile(r"(?:vless|vmess|trojan|ss|ssr|hy2|hysteria2|tuic)://[^\s\"'<>\\]+",
                    re.IGNORECASE)


def extract(text: str) -> list[str]:
    import html as html_mod
    text = html_mod.unescape(text)
    return [m.group(0).strip() for m in URI_RE.finditer(text)]


def fetch(url: str, timeout: int = 20) -> str:
    request = urllib.request.Request(url, headers={"user-agent": "AzadrahRefresh/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read(600_000).decode("utf-8", "ignore")


def endpoint(uri: str) -> tuple[str, int] | None:
    try:
        if uri.startswith("vmess://"):
            payload = uri[8:]
            raw = base64.b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8", "ignore")
            data = json.loads(raw)
            return str(data.get("add", "")), int(data.get("port") or 0)
        parsed = urllib.parse.urlparse(uri)
        host = parsed.hostname
        port = parsed.port
        if host and port:
            return host, int(port)
        if parsed.netloc and ":" in parsed.netloc:
            host, _, port_text = parsed.netloc.rpartition(":")
            return host.lstrip("@").split("@")[-1], int(port_text)
    except Exception:                                   # noqa: BLE001
        return None
    return None


async def probe(uri: str, timeout: float = 4.0) -> float | None:
    target = endpoint(uri)
    if not target or not target[0] or not target[1]:
        return False
    started = time.perf_counter()
    try:
        _reader, writer = await asyncio.wait_for(
            asyncio.open_connection(target[0], target[1]), timeout=timeout)
        elapsed = (time.perf_counter() - started) * 1000
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:                               # noqa: BLE001
            pass
        return elapsed
    except Exception:                                   # noqa: BLE001
        return None


async def filter_healthy(candidates: list[str], budget: int) -> list[tuple[str, float]]:
    healthy: list[tuple[float, str]] = []
    batch = 150
    for start in range(0, min(len(candidates), budget), batch):
        chunk = candidates[start:start + batch]
        results = await asyncio.gather(*(probe(uri) for uri in chunk))
        healthy.extend((ms, uri) for uri, ms in zip(chunk, results) if ms is not None)
        print(f"probed {start + len(chunk)}/{min(len(candidates), budget)} — "
              f"{len(healthy)} healthy", flush=True)
        if len(healthy) >= 400:
            break
    healthy.sort(key=lambda item: item[0])          # fastest (strongest) first
    if healthy:
        print(f"fastest: {healthy[0][0]:.0f}ms · slowest kept: {healthy[-1][0]:.0f}ms", flush=True)
    return [(uri, ms) for ms, uri in healthy]


def decrypt_codes(key_text: str) -> dict[str, list[str]]:
    blob = json.loads(CODES_FILE.read_text(encoding="utf-8"))
    key = hashlib.pbkdf2_hmac("sha256", key_text.encode(), SALT_PREFIX + b"codes",
                              ITERATIONS, 32)
    raw = AESGCM(key).decrypt(base64.b64decode(blob["nonce"]),
                              base64.b64decode(blob["data"]), b"codes")
    return json.loads(raw.decode())


def derive(code: str, plan: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", code.encode(), SALT_PREFIX + plan.encode(),
                               ITERATIONS, 32)


def code_key(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()[:16]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "docs" / "deliver"))
    parser.add_argument("--budget", type=int, default=900)
    parser.add_argument("--per-plan", type=int, default=400)
    args = parser.parse_args()

    key_text = os.getenv("AZD_CODES_KEY", "").strip()
    if not key_text:
        raise SystemExit("AZD_CODES_KEY is required")
    codes = decrypt_codes(key_text)

    sources = [line.strip() for line in (ROOT / "deploy" / "config_sources.txt")
               .read_text(encoding="utf-8").splitlines() if line.strip().startswith("http")]
    candidates: list[str] = []
    seen: set[str] = set()
    for url in sources:
        try:
            for uri in extract(fetch(url)):
                if uri not in seen:
                    seen.add(uri)
                    candidates.append(uri)
        except Exception as exc:                        # noqa: BLE001
            print(f"source failed ({type(exc).__name__}): {url}", flush=True)
    print(f"candidates: {len(candidates)}", flush=True)

    healthy = asyncio.run(filter_healthy(candidates, args.budget))
    print(f"healthy: {len(healthy)}", flush=True)
    if len(healthy) < 40:
        raise SystemExit(f"not enough healthy configs ({len(healthy)}) — keeping the old files")

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    index: dict[str, int] = {}
    plan_names = sorted(codes)
    cursor = 0
    bound = 0
    for rank, plan in enumerate(plan_names):
        entries: dict[str, str] = {}
        for code in codes[plan][:args.per_plan]:
            chosen = [healthy[(cursor + offset) % len(healthy)] for offset in (0, 977, 1954)]
            cursor += 1
            nonce = os.urandom(12)
            blob = AESGCM(derive(code, plan)).encrypt(
                nonce, json.dumps({"c": [u for u, _ in chosen],
                                   "p": [round(ms) for _, ms in chosen],
                                   "at": int(time.time())},
                                  ensure_ascii=False).encode(), plan.encode())
            entries[code_key(code)] = base64.b64encode(nonce + blob).decode()
            index[code_key(code)] = rank
            bound += 1
        (out / f"{plan}.json").write_text(
            json.dumps({"plan": plan, "entries": entries}, separators=(",", ":")),
            encoding="utf-8")
    (out / "index.json").write_text(
        json.dumps({"v": 1, "iterations": ITERATIONS, "plans": plan_names, "keys": index,
                    "refreshed_at": int(time.time()), "healthy": len(healthy)},
                   separators=(",", ":")), encoding="utf-8")
    print(f"delivery refreshed: {bound} codes from {len(healthy)} healthy configs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
