#!/usr/bin/env python3
"""Serverless delivery: a code unlocks a config inside the browser, no server.

The buyer types the 11-digit code the owner sent on Eitaa. The page hashes it,
finds which plan file holds the entry, downloads it and decrypts the config with
a key derived *from the code itself* (PBKDF2 → AES-GCM). Nothing secret is ever
published: the files only contain SHA-256 prefixes and ciphertext, so the shop is
fully static, works on GitHub Pages, and cannot show "service unavailable".

    python deploy/build_delivery.py            # writes docs/deliver/*.json
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import pathlib
import sqlite3
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = pathlib.Path(os.getenv("AZD_DATA_DIR", ROOT / "data"))
ITERATIONS = 60000
SALT_PREFIX = b"azadrah-v1:"


def derive(code: str, plan: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", code.encode(), SALT_PREFIX + plan.encode(),
                               ITERATIONS, 32)


def code_key(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()[:16]


def read_codes() -> dict[str, list[str]]:
    """Both code shapes are accepted: the 26-character letters+digits sheet and
    the older 11-digit sheet (so a code already handed out keeps working)."""
    out: dict[str, list[str]] = {}

    def add(path: pathlib.Path, valid) -> None:
        plan = path.stem
        found = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#") and valid(line.strip())]
        if found:
            bucket = out.setdefault(plan, [])
            bucket.extend(code for code in found if code not in bucket)

    for path in sorted((DATA / "codes_txt26").glob("*.txt")):
        if path.name.startswith("همه"):
            continue
        add(path, lambda c: len(c) == 26 and c.isalnum())
    for path in sorted((DATA / "codes_txt").glob("*.txt")):
        if path.name.startswith("همه"):
            continue
        add(path, lambda c: c.isdigit() and len(c) == 11)
    return out


def healthy_pool(db_path: pathlib.Path) -> list[tuple[str, int]]:
    if not db_path.exists():
        return []
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "select uri from configs where status='approved' and sellable=1 "
            "and assigned_user_id is null order by latency_ms asc, id asc").fetchall()
    finally:
        conn.close()
    seen, pool = set(), []
    for uri in rows:
        uri = uri[0]
        if uri and uri not in seen:
            seen.add(uri)
            pool.append((uri, 180))          # the live refresher fills in real ms
    return pool


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "docs" / "deliver"))
    parser.add_argument("--db", default=str(DATA / "azadrah.db"))
    parser.add_argument("--per-plan", type=int, default=400)
    args = parser.parse_args()

    codes = read_codes()
    pool = healthy_pool(pathlib.Path(args.db))
    if not codes:
        raise SystemExit("no code files — run deploy/export_codes.py first")
    if not pool:
        raise SystemExit("no approved configs to bind")

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    index: dict[str, int] = {}
    plan_names = sorted(codes)
    bound = 0
    cursor = 0
    for plan_rank, plan in enumerate(plan_names):
        entries: dict[str, str] = {}
        for code in codes[plan][:args.per_plan]:
            chosen = [pool[(cursor + offset) % len(pool)] for offset in (0, 977, 1954)]
            cursor += 1
            key = derive(code, plan)
            nonce = os.urandom(12)
            blob = AESGCM(key).encrypt(nonce, json.dumps(
                {"c": [u for u, _ in chosen], "p": [ms for _, ms in chosen],
                 "at": int(time.time())},
                ensure_ascii=False).encode(), plan.encode())
            entries[code_key(code)] = base64.b64encode(nonce + blob).decode()
            index[code_key(code)] = plan_rank
            bound += 1
        (out / f"{plan}.json").write_text(
            json.dumps({"plan": plan, "entries": entries}, separators=(",", ":")),
            encoding="utf-8")

    (out / "index.json").write_text(
        json.dumps({"v": 1, "iterations": ITERATIONS, "plans": plan_names,
                    "keys": index, "refreshed_at": int(time.time()),
                    "healthy": len(pool)}, separators=(",", ":")), encoding="utf-8")
    total = sum(p.stat().st_size for p in out.glob("*.json"))
    print(f"delivery: {bound} codes bound to {len(pool)} healthy configs "
          f"({len(plan_names)} plans, {total / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
