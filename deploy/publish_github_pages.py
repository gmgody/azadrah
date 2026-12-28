#!/usr/bin/env python3
"""Publish the permanent storefront on GitHub Pages — the home that cannot 1033.

A tunnel dies with its connector; a Pages site does not. This commits the
rendered storefront (same renderer as deed.page) into `docs/index.html` of the
shop repository, so the shop has a free, permanent, own-account address:
https://<user>.github.io/<repo>/

    GITHUB_TOKEN=ghp_… python deploy/publish_github_pages.py            # publish
    GITHUB_TOKEN=ghp_… python deploy/publish_github_pages.py --dry-run   # render only
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = pathlib.Path(os.getenv("AZD_DATA_DIR", ROOT / "data"))
sys.path.insert(0, str(ROOT))

from app.services.site_page import render  # noqa: E402
import build_static  # noqa: E402

CARD = os.getenv("AZD_CARD_NUMBER", "6037991928521081")
EITAA = os.getenv("AZD_EITAA_ID", "Tp11zz")
LOCAL_API = os.getenv("AZD_LOCAL_API", "http://127.0.0.1:8010")
STATE = DATA / "github-pages.json"


def token() -> str:
    value = os.getenv("GITHUB_TOKEN", "").strip()
    if value:
        return value
    path = pathlib.Path.home() / ".github-token"
    return path.read_text().strip() if path.exists() else ""


def repo() -> tuple[str, str]:
    full = os.getenv("AZD_GITHUB_REPO", "gmgody/azadrah")
    user, name = full.split("/", 1)
    return user, name


def _api(path: str, tok: str, method: str = "GET", payload: dict | None = None):
    request = urllib.request.Request(
        f"https://api.github.com{path}", method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", "ignore")
        raise SystemExit(f"github: HTTP {exc.code} {path}: {detail}")


def live_mirrors() -> list[str]:
    try:
        with urllib.request.urlopen(f"{LOCAL_API}/api/mirrors", timeout=10) as response:
            data = json.loads(response.read())
        mirrors = [m for m in data.get("mirrors", []) if m.startswith("https://")]
        if mirrors:
            return mirrors
    except (urllib.error.URLError, OSError, json.JSONDecodeError):
        pass
    state = DATA / "mirrors.json"
    if state.exists():
        stored = json.loads(state.read_text(encoding="utf-8"))
        items = stored.get("mirrors", stored) if isinstance(stored, dict) else stored
        return [m if isinstance(m, str) else m.get("url", "") for m in items]
    return []


def live_plans() -> list[dict]:
    """Always the 28 locked plans — computed locally, never fetched from a
    server that might be down (an empty list once wiped the shop's plan grid)."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        from app.services.pricing import catalogue
        found = catalogue()
        if len(found) == 28:
            return found
    except Exception:                                   # noqa: BLE001
        found = []
    try:
        with urllib.request.urlopen(f"{LOCAL_API}/api/plans", timeout=10) as response:
            data = json.loads(response.read())
        plans = data.get("plans", data) if isinstance(data, dict) else data
        plans = [p for p in plans if isinstance(p, dict) and p.get("price_toman")]
        return plans or found
    except (urllib.error.URLError, OSError, json.JSONDecodeError):
        return found


def git_blob_sha(content: bytes) -> str:
    import hashlib
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def sync_delivery(tok: str, user: str, name: str) -> int:
    """Upload docs/deliver/*.json — only the files whose bytes changed."""
    folder = ROOT / "docs" / "deliver"
    if not folder.exists():
        return 0
    uploaded = 0
    for path in sorted(folder.glob("*.json")):
        content = path.read_bytes()
        remote = f"docs/deliver/{path.name}"
        try:
            current = _api(f"/repos/{user}/{name}/contents/{remote}", tok)
            if current.get("sha") == git_blob_sha(content):
                continue
            sha = current.get("sha")
        except SystemExit:
            sha = None
        payload = {"message": f"delivery: {path.name}", "branch": "main",
                   "content": base64.b64encode(content).decode()}
        if sha:
            payload["sha"] = sha
        _api(f"/repos/{user}/{name}/contents/{remote}", tok, "PUT", payload)
        uploaded += 1
    return uploaded


def put_file(tok: str, user: str, name: str, path: str, text: str, message: str) -> bool:
    sha = None
    try:
        current = _api(f"/repos/{user}/{name}/contents/{path}", tok)
        sha = current.get("sha")
    except SystemExit:
        sha = None
    payload = {"message": message, "branch": "main",
               "content": base64.b64encode(text.encode("utf-8")).decode()}
    if sha:
        payload["sha"] = sha
    _api(f"/repos/{user}/{name}/contents/{path}", tok, "PUT", payload)
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    mirrors = [m for m in live_mirrors() if m]
    # the permanent hosts serve the *real* shop (same UI as the backend), with the
    # live address discovery baked in; the summary page is only a last resort
    try:
        page = build_static.build()
    except Exception:                                   # noqa: BLE001
        page = render(mirrors, live_plans(), card=CARD, eitaa=EITAA)
    user, name = repo()
    url = f"https://{user}.github.io/{name}/"

    if args.dry_run:
        print(page[:400])
        print(f"... ({len(page)} bytes) would publish to {url}")
        return 0

    stored = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if stored.get("mirrors") == mirrors and not args.force:
        print(f"github-pages: unchanged — {url}")
        return 0

    tok = token()
    if not tok:
        raise SystemExit("GITHUB_TOKEN (or ~/.github-token) is required")
    worker = ROOT / "dist" / "sw.js"
    if worker.exists():
        put_file(tok, user, name, "docs/sw.js", worker.read_text(encoding="utf-8"),
                 "service worker: offline-first")
    put_file(tok, user, name, "docs/index.html", page,
             f"فروشگاه آزادراه — {len(mirrors)} آدرس زنده")
    synced = sync_delivery(tok, user, name)
    put_file(tok, user, name, "docs/.nojekyll", "", "nojekyll")
    DATA.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"mirrors": mirrors, "url": url}, ensure_ascii=False),
                     encoding="utf-8")
    print(f"github-pages: published {url} ({len(mirrors)} address(es), "
          f"{len(page) / 1024:.0f} KB, {synced} delivery file(s) updated)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
