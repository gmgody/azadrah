#!/usr/bin/env python3
"""Capture UI screenshots from a running deployment into docs/screens/."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.getenv("AZD_BASE", "http://127.0.0.1:8010")
OUT = Path(__file__).parent / "screens"
OUT.mkdir(parents=True, exist_ok=True)


def main() -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 1000}, locale="fa-IR")
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_function("() => !document.querySelector('#device-hint').textContent.includes('در حال شناسایی')")
        page.screenshot(path=str(OUT / "01-auth.png"))

        if page.locator('[data-authtab="register"]').is_disabled():
            page.fill("#login-password", "UiCheck123")
            page.click('#login-form button[type="submit"]')
        else:
            page.click('[data-authtab="register"]')
            page.fill("#reg-username", "shot" + os.urandom(2).hex())
            page.fill("#reg-password", "UiCheck123")
            page.click('#register-form button[type="submit"]')
        page.wait_for_selector("#tabs:not(.hidden)", timeout=20000)

        for view, name in [("test", "02-test"), ("shop", "03-shop"), ("orders", "04-orders"),
                           ("ai", "05-ai"), ("access", "06-access")]:
            page.click(f'[data-view="{view}"]')
            page.wait_for_timeout(900)
            page.screenshot(path=str(OUT / f"{name}.png"))

        page.click('[data-view="shop"]')
        page.wait_for_timeout(600)
        page.click("#volume-chips .chipbtn >> nth=0")
        page.click("#duration-chips .chipbtn >> nth=0")
        page.click("#create-order")
        page.wait_for_selector("#payment-card:not(.hidden)", timeout=20000)
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / "07-payment.png"))

        mobile = browser.new_page(viewport={"width": 390, "height": 844}, locale="fa-IR",
                                  is_mobile=True, has_touch=True)
        mobile.goto(BASE, wait_until="networkidle")
        mobile.wait_for_timeout(1500)
        mobile.screenshot(path=str(OUT / "08-mobile.png"))
        browser.close()
    print("saved", sorted(p.name for p in OUT.glob("*.png")))


if __name__ == "__main__":
    main()
