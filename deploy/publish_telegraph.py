"""Publish the live addresses on telegra.ph — a free, permanent, no-account page.

telegra.ph has no sign-up: createPage returns an anonymous edit token, and
editPage rewrites the same URL for ever. So the shop gets a second permanent
door that never changes address and never runs out of quota.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STATE = DATA / "telegraph.json"
API = "https://api.telegra.ph"
TITLE = "Azadrah-live"   # ASCII on purpose: the address stays short and pasteable

TITLE_TEXT = "آزادراه"


def _call(method: str, **params) -> dict:
    payload = urllib.parse.urlencode(
        {k: (json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v)
         for k, v in params.items()}
    ).encode()
    req = urllib.request.Request(f"{API}/{method}", data=payload)
    with urllib.request.urlopen(req, timeout=45) as response:
        return json.loads(response.read())


def live_mirrors() -> list[str]:
    mirrors_file = DATA / "mirrors.json"
    if mirrors_file.exists():
        try:
            data = json.loads(mirrors_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
        items = data.get("mirrors") if isinstance(data, dict) else data
        if isinstance(items, list) and items:
            return [m if isinstance(m, str) else m.get("url", "")
                    for m in items if (m if isinstance(m, str) else m.get("url"))]
    portal = os.environ.get("AZD_PORTAL_URL", "https://azadrah.deed.page/")
    return [portal]


def content(mirrors: list[str]) -> list[dict]:
    nodes: list[dict] = [
        {"tag": "h3", "children": ["آزادراه — آدرس‌های زندهٔ فروشگاه"]},
        {"tag": "p", "children": [
            "این صفحه آدرس‌های زندهٔ فروشگاه ",
            {"tag": "strong", "children": ["آزادراه"]},
            " است. آدرس‌ها خودکار و هر چند دقیقه به‌روز می‌شوند؛ اگر یکی باز نشد، بعدی را بزن.",
        ]},
    ]
    for index, url in enumerate(mirrors, start=1):
        nodes.append({"tag": "h4", "children": [f"آدرس {index}"]})
        nodes.append({"tag": "p", "children": [
            {"tag": "a", "attrs": {"href": url}, "children": [url]},
        ]})
    nodes += [
        {"tag": "hr"},
        {"tag": "h3", "children": ["چطور بخرم؟"]},
        {"tag": "ol", "children": [
            {"tag": "li", "children": ["وارد سایت شو، ثبت‌نام کن (بدون ایمیل و شماره)."]},
            {"tag": "li", "children": ["پلن را بخر و مبلغ را به کارت ۶۰۳۷۹۹۱۹۲۸۵۲۱۰۸۱ واریز کن."]},
            {"tag": "li", "children": ["کد ۱۱ رقمی را در ایتا @Tp11zz بگیر و در کارت سفارش بزن."]},
            {"tag": "li", "children": ["کانفیگ آماده را کپی کن و در v2rayNG وارد کن."]},
        ]},
        {"tag": "h3", "children": ["اگر Error 1033 دیدی"]},
        {"tag": "p", "children": [
            "یعنی آن آدرس همان لحظه عوض شده. همین صفحه را دوباره باز کن و آدرس تازه را بردار.",
        ]},
        {"tag": "p", "children": [{"tag": "em", "children": [
            "بدون وعدهٔ قطعی: هیچ سرویس رایگانی تضمین همیشگی نمی‌دهد؛ این صفحه فقط آدرس‌های "
            "سالمِ همان لحظه را نشان می‌دهد.",
        ]}]},
    ]
    return nodes


def main() -> int:
    args = set(sys.argv[1:])
    mirrors = [m for m in live_mirrors() if m]
    nodes = content(mirrors)
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if state.get("mirrors") == mirrors and not ({"--force", "--publish"} & args):
        print("telegraph: unchanged — no rewrite needed")
        return 0
    if "--dry-run" in args or (not state.get("token") and "--publish" not in args):
        print(json.dumps(nodes, ensure_ascii=False, indent=1)[:600])
        if not state.get("token"):
            print("\n(first run needs --publish to create the page)")
            return 0
    try:
        token = state.get("token")
        if not token:
            # telegra.ph no longer accepts truly anonymous pages: one call mints a
            # free account token (no e-mail, no phone) which is then kept for ever.
            account = _call("createAccount", short_name="Azadrah",
                            author_name="Azadrah")
            if not account.get("ok"):
                print(f"telegraph: account refused: {account.get('error')}")
                return 1
            token = account["result"]["access_token"]
            state["token"] = token
        if state.get("token") and state.get("path"):
            result = _call("editPage", access_token=state["token"],
                           title=TITLE, author_name="Azadrah",
                           path=state["path"], content=nodes,
                           return_content="false")
        else:
            result = _call("createPage", access_token=token, title=TITLE,
                           author_name="Azadrah", content=nodes,
                           return_content="false")
    except Exception as exc:  # network hiccup must never kill the supervisor
        print(f"telegraph: publish failed: {type(exc).__name__}: {exc}")
        return 1
    if not result.get("ok"):
        print(f"telegraph: API said no: {result.get('error')}")
        return 1
    page = result["result"]
    STATE.write_text(json.dumps({"token": page.get("access_token", state.get("token")),
                                 "path": page["path"], "url": page["url"],
                                 "mirrors": mirrors}, ensure_ascii=False),
                     encoding="utf-8")
    print(f"telegraph: published {page['url']} ({len(mirrors)} address(es))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
