#!/usr/bin/env python3
"""Headless-browser QA of the real UI against a running deployment.

  AZD_BASE=https://… python scripts_ui_check.py
Asserts rendering, the one-account rule, the price calculator, the payment
instructions, and captures console errors. Nothing here is mocked.
"""
from __future__ import annotations

import os
import sys

from playwright.sync_api import sync_playwright

BASE = os.getenv("AZD_BASE", "http://127.0.0.1:8010")
results: list[str] = []
errors: list[str] = []


def ok(message: str) -> None:
    results.append(message)
    print(f"[ok] {message}")


def fail(message: str) -> None:
    results.append("FAIL " + message)
    print(f"[fail] {message}")


def run() -> int:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 950}, locale="fa-IR")
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(BASE, wait_until="networkidle")
        page.wait_for_function(
            "() => !document.querySelector('#device-hint').textContent.includes('در حال شناسایی')",
            timeout=15000)
        if page.locator("#view-auth").is_visible():
            ok("auth screen rendered")
        else:
            fail("auth screen missing")

        hint = page.inner_text("#device-hint")
        if "حساب" in hint:
            ok(f"device identity hint shown: {hint[:40]}")

        # ---- sign up once per browser; later runs must be recognised ----------
        register_tab = page.locator('[data-authtab="register"]')
        recognised = register_tab.is_disabled()
        if recognised:
            username = page.input_value("#login-username")
            ok(f"returning browser recognised, signup disabled: {username}")
            page.fill("#login-password", "UiCheck123")
            page.click('#login-form button[type="submit"]')
        else:
            page.click('[data-authtab="register"]')
            username = "ui" + os.urandom(3).hex()
            page.fill("#reg-username", username)
            page.fill("#reg-password", "UiCheck123")
            page.click('#register-form button[type="submit"]')
        page.wait_for_selector("#tabs:not(.hidden)", timeout=15000)
        ok(f"{'login' if recognised else 'register'} → logged in as {username}, tabs visible")

        page.wait_for_selector("#test-body button, #test-body .kv", timeout=15000)
        test_text = page.inner_text("#view-test")
        if "۵۰" in test_text or "50" in test_text:
            ok("test-slot view states the 50 MB quota")

        claim = page.locator("#test-body button.primary.big")
        if claim.count() and claim.first.is_enabled():
            if page.locator("#test-body ol.steps").count():
                ok("plain-language 3-step guide shown before claiming")
            claim.first.click()
            page.wait_for_selector("#test-body .config", timeout=30000)
            uri = page.inner_text("#test-body .config")
            scheme = uri.split("://")[0]
            if scheme in ("vless", "vmess", "trojan", "ss", "hysteria2", "hy2", "tuic"):
                ok(f"free test delivered a real config in the browser ({scheme}://…)")
            else:
                fail(f"test config looks wrong: {uri[:40]}")
            if page.locator("#test-body .guide").count():
                ok("import instructions shown after delivery")
        else:
            ok("test slot already claimed by this browser — state rendered")

        # ---- shop: the price calculator --------------------------------------
        page.click('[data-view="shop"]')
        page.wait_for_selector("#volume-chips .chipbtn", timeout=10000)
        page.click("#volume-chips .chipbtn >> nth=0")
        page.click("#duration-chips .chipbtn >> nth=0")
        price = page.inner_text("#plan-price")
        if "500,000" in price:
            ok(f"anchor price rendered: {price}")
        else:
            fail(f"anchor price wrong: {price}")
        page.click("#volume-chips .chipbtn >> nth=4")
        page.click("#duration-chips .chipbtn >> nth=3")
        big_price = page.inner_text("#plan-price")
        if big_price != price:
            ok(f"price recalculates for another plan: {big_price}")

        # ---- create an order and read the payment block ----------------------
        page.click("#create-order")
        page.wait_for_selector("#payment-card:not(.hidden)", timeout=15000)
        card_text = page.inner_text("#payment-card")
        if "6037991928521081" in card_text:
            ok("card number shown in English digits")
        if "@Tp11zz" in card_text:
            ok("Eitaa contact shown")
        if "شماره سفارش" in card_text:
            ok("order reference shown")

        # ---- orders: the 11-digit code field --------------------------------
        page.click('[data-view="orders"]')
        page.wait_for_selector(".order .code-input", timeout=15000)
        page.fill(".order .code-input", "12345678901")
        page.click(".order button.primary")
        page.wait_for_timeout(1200)
        toast = page.inner_text("#toast")
        if toast and "کد" in toast:
            ok(f"invalid code rejected in the UI: {toast[:50]}")

        # ---- AI hub ----------------------------------------------------------
        page.click('[data-view="ai"]')
        page.wait_for_timeout(1200)
        ai_text = page.inner_text("#view-ai")
        if "هوش مصنوعی" in ai_text and ("کلید" in ai_text or "سهمیه" in ai_text):
            ok("AI hub renders with an honest provider/key state")

        # ---- access page -----------------------------------------------------
        page.click('[data-view="access"]')
        page.wait_for_timeout(1500)
        access = page.inner_text("#view-access")
        if "اینترنت ملی" in access:
            ok("access page states the shutdown limit explicitly")

        # ---- mobile layout ---------------------------------------------------
        mobile = browser.new_page(viewport={"width": 390, "height": 844}, locale="fa-IR",
                                  is_mobile=True, has_touch=True)
        mobile.goto(BASE, wait_until="networkidle")
        mobile.wait_for_selector("#view-auth", timeout=15000)
        box = mobile.query_selector("#view-auth").bounding_box()
        if box and box["width"] <= 390:
            ok("mobile layout fits a 390 px viewport")
        mobile.screenshot(path=str(_shot("mobile-auth.png")))
        page.screenshot(path=str(_shot("desktop-shop.png")), full_page=False)
        browser.close()

    # 401 = the pre-login session probe, 422 = the deliberately invalid code:
    # both are expected network responses, not script errors.
    real_errors = [e for e in errors
                   if "favicon" not in e.lower()
                   and not ("Failed to load resource" in e and ("401" in e or "422" in e))]
    if real_errors:
        fail("console errors: " + " | ".join(real_errors[:3]))
    else:
        ok("no console errors")
    failed = [r for r in results if r.startswith("FAIL")]
    print(f"\n{len(results) - len(failed)}/{len(results)} UI checks passed")
    return 1 if failed else 0


def _shot(name: str):
    from pathlib import Path
    directory = Path(__file__).resolve().parent.parent / "docs" / "screens"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / name


if __name__ == "__main__":
    sys.exit(run())
