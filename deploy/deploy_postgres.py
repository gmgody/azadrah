#!/usr/bin/env python3
"""Create a Render Postgres, hand its URL to the web service, and verify it.

Render requires a card on file even for the free database plan, so this script
prints exactly what is missing instead of failing silently.

    RENDER_API_KEY=… python deploy/deploy_postgres.py --service azadrah
    RENDER_API_KEY=… python deploy/deploy_postgres.py --service azadrah --wire
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

API = "https://api.render.com/v1"


def call(method: str, path: str, key: str, payload: dict | None = None):
    request = urllib.request.Request(
        f"{API}{path}", method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:600].decode("utf-8", "ignore")
        if "Payment information" in detail:
            raise SystemExit("render: a card must be added first — "
                             "https://dashboard.render.com/billing")
        raise SystemExit(f"render: HTTP {exc.code} on {method} {path}: {detail}")


def key() -> str:
    value = os.getenv("RENDER_API_KEY", "").strip()
    if value:
        return value
    path = pathlib.Path.home() / ".render-api-key"
    if path.exists():
        return path.read_text().strip()
    raise SystemExit("RENDER_API_KEY is required")


def owner(key_: str) -> str:
    data = call("GET", "/owners?limit=5", key_)
    return data[0]["owner"]["id"]


def service_id(key_: str, name: str) -> str:
    data = call("GET", "/services?limit=100", key_)
    for item in data:
        service = item.get("service", item)
        if service.get("name") == name:
            return service["id"]
    raise SystemExit(f"render: service {name!r} not found — deploy it first")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--service", default="azadrah")
    parser.add_argument("--name", default="azadrah-db")
    parser.add_argument("--region", default="frankfurt")
    parser.add_argument("--plan", default="free")
    parser.add_argument("--wire", action="store_true", help="set DATABASE_URL on the service")
    args = parser.parse_args()

    k = key()
    existing = call("GET", "/postgres?limit=50", k)
    record = None
    for item in existing:
        pg = item.get("postgres", item)
        if pg.get("name") == args.name:
            record = pg
            break
    if record is None:
        created = call("POST", "/postgres", k, {
            "name": args.name, "ownerId": owner(k), "plan": args.plan,
            "region": args.region, "version": "16", "diskSizeGB": 1})
        record = created.get("postgres", created)
        print(f"render: created postgres {record['id']}")
    else:
        print(f"render: postgres exists ({record['id']})")

    postgres_id = record["id"]
    for _ in range(40):
        info = call("GET", f"/postgres/{postgres_id}/connection-info", k)
        if info.get("internalConnectionString"):
            break
        time.sleep(10)
    internal = info.get("internalConnectionString", "")
    external = info.get("externalConnectionString", "")
    print("internal:", "set" if internal else "pending")
    print("external:", "set" if external else "pending")
    if not internal:
        print("still provisioning — re-run in a few minutes")
        return 0

    if args.wire:
        sid = service_id(k, args.service)
        url = internal if internal.startswith("postgres") else external
        call("PUT", f"/services/{sid}/env-vars/DATABASE_URL", k, {"value": url})
        print("render: DATABASE_URL set on the service")
        call("POST", f"/services/{sid}/deploys", k, {"clearCache": "do_not_clear"})
        print("render: redeploy requested")
    else:
        print("run again with --wire to attach it to the service")
    return 0


if __name__ == "__main__":
    sys.exit(main())
