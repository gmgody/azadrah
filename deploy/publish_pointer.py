#!/usr/bin/env python3
"""Publish a permanent "portal" page that always lists the live addresses.

Tunnels are temporary by nature: every provider hands out a new address when it
reconnects. A shop needs one address that never changes, so this page lives on
permanent static hosting and is rewritten whenever the live tunnel list changes.

    python deploy/publish_pointer.py            # publish / refresh
    python deploy/publish_pointer.py --dry-run  # print the HTML only

Token: $DEED_TOKEN or /home/user/.deed-page-token. Slug: $AZD_POINTER_SLUG
(default `azadrah`). The resulting URL is stored in data/pointer-url.txt.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("AZD_DATA_DIR", ROOT / "data"))
LOCAL_API = os.getenv("AZD_LOCAL_API", "http://127.0.0.1:8010")
SLUG = os.getenv("AZD_POINTER_SLUG", "azadrah")
CARD = os.getenv("AZD_CARD_NUMBER", "6037991928521081")
EITAA = os.getenv("AZD_EITAA_ID", "Tp11zz")


def token() -> str:
    explicit = os.getenv("DEED_TOKEN", "")
    if explicit:
        return explicit
    for candidate in (Path("/home/user/.deed-page-token"), DATA / "deed-token"):
        if candidate.exists():
            return candidate.read_text(encoding="utf-8").strip()
    return ""


def live_mirrors() -> list[str]:
    """Ask the running app; fall back to the supervisor's stored state."""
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
        try:
            stored = json.loads(state.read_text(encoding="utf-8"))
            items = stored.get("mirrors", stored) if isinstance(stored, dict) else stored
            return [item["url"] for item in items
                    if isinstance(item, dict) and str(item.get("url", "")).startswith("https://")]
        except (OSError, json.JSONDecodeError, KeyError, TypeError):
            pass
    return []


def live_plans() -> list[dict]:
    try:
        with urllib.request.urlopen(f"{LOCAL_API}/api/plans", timeout=10) as response:
            data = json.loads(response.read())
        plans = data.get("plans", data) if isinstance(data, dict) else data
        return [p for p in plans if isinstance(p, dict) and p.get("price_toman")]
    except (urllib.error.URLError, OSError, json.JSONDecodeError):
        return []


def render(mirrors: list[str]) -> str:
    from app.services.site_page import render as render_site  # noqa: PLC0415
    return render_site(mirrors, live_plans(), card=CARD, eitaa=EITAA)


def _legacy_render(mirrors: list[str]) -> str:
    stamp = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    buttons = "\n".join(
        f'<a class="go" href="{html.escape(url)}" rel="noopener">{html.escape(url)}</a>'
        for url in mirrors) or '<p class="warn">هیچ آدرس زنده‌ای الان ثبت نشده؛ چند دقیقهٔ دیگر همین صفحه راrefresh کنید.</p>'
    return f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>آزادراه — درِ ورود</title>
<style>
:root{{--bg:#070b12;--card:#0f1520;--line:#243044;--ink:#e9eef7;--muted:#93a4bd;
--ok:#4de2b1;--accent:#6aa9ff}}
*{{box-sizing:border-box}}
body{{margin:0;background:radial-gradient(1200px 600px at 80% -10%,#123 0%,var(--bg) 60%);
color:var(--ink);font-family:Vazirmatn,"Segoe UI",Tahoma,system-ui,sans-serif;line-height:1.9}}
main{{max-width:720px;margin:0 auto;padding:28px 18px 60px}}
h1{{font-size:26px;margin:8px 0 4px}}
.sub{{color:var(--muted);font-size:14px;margin:0 0 22px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:18px;margin:14px 0}}
h2{{font-size:17px;margin:0 0 10px}}
.go{{display:block;background:linear-gradient(180deg,#4de2b1,#2fbf95);color:#04231b;
font-weight:700;text-decoration:none;border-radius:12px;padding:12px 14px;margin:8px 0;
word-break:break-all;font-size:14px;direction:ltr;text-align:center}}
ol,ul{{padding-inline-start:20px;color:var(--muted);font-size:14px}}
b{{color:var(--ink)}}
.card-num{{font-variant-numeric:tabular-nums;direction:ltr;font-size:19px;letter-spacing:.08em;
background:rgba(77,226,177,.08);border:1px solid rgba(77,226,177,.3);border-radius:10px;
padding:8px 12px;display:inline-block;color:var(--ok)}}
.warn{{color:#ffd479;font-size:14px}}
.limits{{border-color:rgba(255,212,121,.35);background:rgba(255,212,121,.06);font-size:13.5px;color:#f0d9a3}}
footer{{color:var(--muted);font-size:12.5px;text-align:center;margin-top:26px}}
</style>
</head>
<body>
<main>
  <h1>آزادراه</h1>
  <p class="sub">دسترسی آزاد به اینترنت — این صفحه همیشه همین آدرس می‌ماند و آدرس‌های زندهٔ سایت را نشان می‌دهد.</p>

  <div class="card">
    <h2>۱) از یکی از این آدرس‌ها وارد شو</h2>
    {buttons}
    <p class="sub" style="margin:10px 0 0">آخرین به‌روزرسانی: {stamp}</p>
  </div>

  <div class="card">
    <h2>۲) داخل سایت چه کنم؟</h2>
    <ol>
      <li>یک <b>نام کاربری و رمز</b> بساز (نه ایمیل، نه شماره).</li>
      <li>دکمهٔ سبز <b>«دریافت کانفیگ رایگان ۵۰ مگابایتی»</b> را بزن.</li>
      <li>«کپی کانفیگ» → برنامهٔ <b>v2rayNG</b> (اندروید) یا <b>Hiddify</b> (آیفون) → Import from clipboard.</li>
    </ol>
  </div>

  <div class="card">
    <h2>۳) خرید اشتراک</h2>
    <p>مبلغ را به کارت زیر بریز، عکس فیش را در ایتا به <b>@{html.escape(EITAA)}</b> بفرست به‌همراه
      <b>شمارهٔ سفارش</b>؛ کد ۱۱ رقمی می‌گیری و در سایت وارد می‌کنی.</p>
    <p class="card-num">{html.escape(CARD)}</p>
  </div>

  <div class="card limits">
    <b>صادقانه:</b> هیچ سرویسی نمی‌تواند تضمین کند در قطعی کامل ارتباطات بین‌المللی (اینترنت ملی)
    دسترسی برقرار بماند. این صفحه فقط جای امنِ پیدا کردنِ آدرسِ فعلی است؛ اگر یکی از آدرس‌ها باز
    نشد، بعدی را امتحان کن. آدرس‌های جدید هم در کانال ایتا <b>@{html.escape(EITAA)}</b> اعلام می‌شوند.
  </div>

  <footer>آزادراه · تحویل خودکار کانفیگ · هر کانفیگ قبل از تحویل تست می‌شود</footer>
</main>
</body>
</html>
"""


STATE = DATA / "pointer-state.json"


def unchanged(mirrors: list[str]) -> bool:
    """The page only needs a rewrite when the advertised set actually changed."""
    if not STATE.exists():
        return False
    try:
        stored = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return stored.get("mirrors") == mirrors


def remember(mirrors: list[str], url: str) -> None:
    STATE.write_text(json.dumps({"mirrors": mirrors, "url": url,
                                 "at": int(time.time())}, ensure_ascii=False),
                     encoding="utf-8")


def publish(page: str) -> dict:
    key = token()
    if not key:
        raise SystemExit("no deed.page token found (set DEED_TOKEN)")
    query = urllib.parse.urlencode({"slug": SLUG, "ref": "azadrah-portal"})
    request = urllib.request.Request(
        f"https://deed.page/v1/sites?{query}", data=page.encode("utf-8"), method="PUT",
        headers={"Content-Type": "text/html; charset=utf-8",
                 "X-Client": "Azadrah", "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:400].decode("utf-8", "ignore")
        return {"ok": False, "status": exc.code, "error": detail}
    if body.get("url"):
        (DATA / "pointer-url.txt").write_text(body["url"] + "\n", encoding="utf-8")
    return body


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--force", action="store_true", help="rewrite even if unchanged")
    args = parser.parse_args()
    mirrors = live_mirrors()
    if not args.dry_run and not args.force and mirrors and unchanged(mirrors):
        if not args.quiet:
            print("portal: unchanged — no rewrite needed")
        return 0
    page = render(mirrors)
    if args.dry_run:
        print(page)
        return 0
    result = publish(page)
    if result.get("ok") and result.get("url"):
        remember(mirrors, result["url"])
    elif not args.quiet:
        print(f"portal: publish not applied (HTTP {result.get('status', '?')}) "
              f"{(result.get('error') or '')[:120]}")
    note = result.get("message_for_user") or result.get("agent_hint") or ""
    if not args.quiet:
        print(json.dumps({k: result.get(k) for k in ("ok", "url", "slug", "permanent", "version")},
                         ensure_ascii=False))
        if note:
            print("deed.page:", note)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
