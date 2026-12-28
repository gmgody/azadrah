#!/usr/bin/env python3
"""Merge the plain-text code sheets into the encrypted list the CI decrypts.

    AZD_CODES_KEY=… python deploy/merge_codes_enc.py

`private/codes.enc` is what `.github/workflows/refresh.yml` reads, so every code
the owner can hand out must be in here. Both shapes are merged:
`data/codes_txt26/<PLAN>.txt` (26 characters) and the legacy
`data/codes_txt/<PLAN>.txt` (11 digits). Existing entries are never dropped.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = pathlib.Path(__file__).resolve().parent.parent
CODES_FILE = ROOT / "private" / "codes.enc"
SALT_PREFIX = b"azadrah-v1:"
ITERATIONS = 60000


def key_from(text: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", text.encode(), SALT_PREFIX + b"codes", ITERATIONS, 32)


def decrypt(key_text: str) -> dict[str, list[str]]:
    blob = json.loads(CODES_FILE.read_text(encoding="utf-8"))
    raw = AESGCM(key_from(key_text)).decrypt(base64.b64decode(blob["nonce"]),
                                             base64.b64decode(blob["data"]), b"codes")
    return json.loads(raw.decode())


def encrypt(key_text: str, codes: dict[str, list[str]]) -> None:
    nonce = os.urandom(12)
    data = AESGCM(key_from(key_text)).encrypt(nonce, json.dumps(codes, sort_keys=True).encode(), b"codes")
    CODES_FILE.parent.mkdir(parents=True, exist_ok=True)
    CODES_FILE.write_text(json.dumps({"nonce": base64.b64encode(nonce).decode(),
                                      "data": base64.b64encode(data).decode()}), encoding="utf-8")
    CODES_FILE.chmod(0o600)


def sheets(directory: pathlib.Path, valid) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    if not directory.exists():
        return out
    for path in sorted(directory.glob("*.txt")):
        if path.name.startswith("همه"):
            continue
        found = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#") and valid(line.strip())]
        if found:
            out[path.stem] = found
    return out


def main() -> int:
    key_text = os.getenv("AZD_CODES_KEY", "").strip()
    if not key_text:
        raise SystemExit("AZD_CODES_KEY is required")
    current = decrypt(key_text) if CODES_FILE.exists() else {}
    merged = {plan: list(codes) for plan, codes in current.items()}
    added = 0
    for source, valid in ((ROOT / "data" / "codes_txt26", lambda c: len(c) == 26 and c.isalnum()),
                          (ROOT / "data" / "codes_txt", lambda c: c.isdigit() and len(c) == 11)):
        for plan, codes in sheets(source, valid).items():
            bucket = merged.setdefault(plan, [])
            for code in codes:
                if code not in bucket:
                    bucket.append(code)
                    added += 1
    encrypt(key_text, merged)
    total = sum(len(v) for v in merged.values())
    print(f"codes.enc: {len(merged)} plans · {total} codes (+{added} new)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
