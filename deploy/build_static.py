#!/usr/bin/env python3
"""Bundle the real shop (HTML + CSS + JS) into ONE file for permanent static hosts.

The app is served by the backend on a tunnel today; the same UI is also published
to GitHub Pages and deed.page, which are permanent. Those hosts cannot run Python
and cannot set cookies, so the bundle:

  * probes the live tunnel addresses and picks one that answers right now,
  * rewrites `/api/...` calls to that address,
  * keeps the session token in localStorage and sends it as `Authorization: Bearer`,
  * shows a Persian fallback screen (with every known address + Eitaa) when no
    backend answers, instead of a blank page.

    python deploy/build_static.py            # writes dist/index.html
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
DATA = pathlib.Path(os.getenv("AZD_DATA_DIR", ROOT / "data"))
LOCAL_API = os.getenv("AZD_LOCAL_API", "http://127.0.0.1:8010")
EITAA = os.getenv("AZD_EITAA_ID", "Tp11zz")

BOOT = """
<script>
/* ---- آزادراه: permanent-host bootstrap ---------------------------------- */
window.__AZD_EITAA__ = %(eitaa)s;
window.__AZD_PLANS__ = %(plans)s;
window.__AZD_CARD__ = %(card)s;
(function () {
  var CANDIDATES = %(candidates)s;
  var BASE_KEY = 'azd.api.base', TOK_KEY = 'azd.token';
  var base = null, discovering = null;

  function store(k, v) { try { if (v) localStorage.setItem(k, v); } catch (e) {} }
  function read(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }

  function apiWorks(url, ms) {
    var ctrl = ('AbortController' in window) ? new AbortController() : null;
    var timer = setTimeout(function () { if (ctrl) ctrl.abort(); }, ms);
    return fetch(url + '/api/bootstrap?cb=' + Date.now(), {
      mode: 'cors', cache: 'no-store', signal: ctrl ? ctrl.signal : undefined
    }).then(function (r) { clearTimeout(timer); return r.ok ? url : null; })
      .catch(function () { clearTimeout(timer); return null; });
  }

  function probe(url, ms) {
    var ctrl = ('AbortController' in window) ? new AbortController() : null;
    var timer = setTimeout(function () { if (ctrl) ctrl.abort(); }, ms);
    /* an opaque request cannot read the body, but it does tell us the host
       answered — and it keeps the console free of CORS noise */
    return fetch(url + '/api/health?cb=' + Date.now(), {
      mode: 'no-cors', cache: 'no-store', signal: ctrl ? ctrl.signal : undefined
    }).then(function () { clearTimeout(timer); return apiWorks(url, 4000); })
      .catch(function () { clearTimeout(timer); return null; });
  }

  function discover() {
    if (discovering) return discovering;
    var saved = read(BASE_KEY);
    var list = saved ? [saved].concat(CANDIDATES.filter(function (u) { return u !== saved; }))
                     : CANDIDATES.slice();
    discovering = new Promise(function (resolve) {
      if (!list.length) return resolve(null);
      var done = false;
      list.forEach(function (url) {
        probe(url, 6000).then(function (ok) {
          if (done || !ok) return;
          done = true; base = ok; store(BASE_KEY, ok); resolve(ok);
        });
      });
      setTimeout(function () { if (!done) resolve(null); }, 7000);
    });
    return discovering;
  }

  var nativeFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    init = init || {};
    var url = (typeof input === 'string') ? input : (input && input.url) || '';
    var cross = url.indexOf('/api/') === 0 || url.indexOf('/static/') === 0;
    var go = cross ? (base ? Promise.resolve(base) : discover()) : Promise.resolve(null);
    return go.then(function (selected) {
      var target = input;
      if (cross) {
        if (!selected) throw new Error('no-api');
        target = selected + url;
      }
      var headers = new Headers(init.headers || {});
      var token = read(TOK_KEY);
      if (token && String(target).indexOf('/api/') > -1 && !headers.has('Authorization')) {
        headers.set('Authorization', 'Bearer ' + token);
      }
      init.headers = headers;
      if (cross) {
        /* the backend is another origin: cookies would need credentials mode,
           so the session travels as a bearer token instead */
        init.credentials = 'omit';
        init.mode = 'cors';
      }
      return nativeFetch(target, init).then(function (response) {
        if (String(target).indexOf('/api/auth/') > -1) {
          response.clone().json().then(function (data) {
            if (data && data.token) store(TOK_KEY, data.token);
            if (data && data.user && data.user.id === false) store(TOK_KEY, '');
          }).catch(function () {});
        }
        return response;
      });
    });
  };

  function registerWorker() {
    if (!('serviceWorker' in navigator)) return;
    if (location.protocol !== 'https:' && location.hostname !== '127.0.0.1'
        && location.hostname !== 'localhost') return;
    navigator.serviceWorker.register('sw.js').catch(function () {});
  }

  function fallback() {
    var host = document.createElement('div');
    host.setAttribute('dir', 'rtl');
    host.style.cssText = 'position:fixed;inset:0;z-index:9999;display:flex;align-items:center;' +
      'justify-content:center;background:#070b12;color:#e9eef7;font-family:Tahoma,sans-serif;padding:22px';
    var items = CANDIDATES.map(function (u) {
      return '<li style="margin:6px 0"><a href="' + u + '" style="color:#6aa9ff;word-break:break-all">' + u + '</a></li>';
    }).join('');
    host.innerHTML = '<div style="max-width:520px;background:#0f1520;border:1px solid #243044;' +
      'border-radius:18px;padding:20px;line-height:2"><h2 style="margin:0 0 8px">آزادراه</h2>' +
      '<p style="color:#93a4bd;font-size:14px;margin:0 0 12px">هیچ آدرس زنده‌ای در این لحظه جواب نداد. ' +
      'سایت‌های موقت هر چند دقیقه آدرس عوض می‌کنند؛ یکی از آدرس‌های زیر را باز کن یا در ایتا پیام بده:</p>' +
      '<ul style="padding-inline-start:18px;margin:0 0 12px">' + items + '</ul>' +
      '<p style="font-size:13px;color:#93a4bd">پشتیبانی: ایتا @' + window.__AZD_EITAA__ + '</p>' +
      '<button id="azd-retry" style="background:linear-gradient(180deg,#4de2b1,#2fbf95);border:0;' +
      'border-radius:10px;padding:10px 16px;font-weight:700;color:#04231b;cursor:pointer">' +
      'بررسی مجدد</button></div>';
    document.body.appendChild(host);
    var btn = host.querySelector('#azd-retry');
    btn.onclick = function () { location.reload(); };
  }

  function showShop() {
    /* The shop never waits for a server: plans, the card and code→config
       delivery are all local, so this is the first paint, always. */
    document.body.classList.add('azd-shop-mode');
    if (window.__AZD_SHOW_SHOP__) window.__AZD_SHOW_SHOP__();
    else fallback();
    registerWorker();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', showShop);
  } else {
    showShop();
  }
  window.__AZD_SHOW_SHOP_ON_DEMAND__ = showShop;
})();
</script>
"""


def plans() -> list[dict]:
    """The 28 plans, always. The price list is computed locally from the locked
    anchor (2 GB / 1 day = 500,000 toman), so a build never depends on a server
    being up — that is what once emptied the shop."""
    import sys
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        from app.services.pricing import catalogue      # noqa: WPS433
        found = catalogue()
    except Exception:                                   # noqa: BLE001
        found = []
    if len(found) == 28:
        return found
    try:                                                # last resort: the live backend
        with urllib.request.urlopen(f"{LOCAL_API}/api/plans", timeout=10) as response:
            data = json.loads(response.read())
        live = data.get("plans", data) if isinstance(data, dict) else data
        live = [p for p in live if isinstance(p, dict) and p.get("price_toman")]
        if live:
            return live
    except (urllib.error.URLError, OSError, json.JSONDecodeError):
        pass
    return found


def mirrors() -> list[str]:
    try:
        with urllib.request.urlopen(f"{LOCAL_API}/api/mirrors", timeout=10) as response:
            data = json.loads(response.read())
        found = [m for m in data.get("mirrors", []) if m.startswith("https://")]
        if found:
            return found
    except (urllib.error.URLError, OSError, json.JSONDecodeError):
        pass
    state = DATA / "mirrors.json"
    if state.exists():
        stored = json.loads(state.read_text(encoding="utf-8"))
        items = stored.get("mirrors", stored) if isinstance(stored, dict) else stored
        return [m if isinstance(m, str) else m.get("url", "") for m in items if m]
    return []


SHOP = """
<style>
#azd-shop{direction:rtl;font-family:Vazirmatn,"Segoe UI",Tahoma,system-ui,sans-serif;
background:radial-gradient(1200px 600px at 80% -10%,#11273a 0%,#070b12 62%);color:#e9eef7;
position:fixed;inset:0;z-index:9998;overflow:auto;line-height:1.9}
#azd-shop .wrap{max-width:760px;margin:0 auto;padding:22px 16px 60px}
#azd-shop h1{font-size:22px;margin:0 0 2px}
#azd-shop .sub{color:#93a4bd;font-size:13px;margin:0 0 18px}
#azd-shop .card{background:#0f1520;border:1px solid #243044;border-radius:18px;padding:16px;margin:14px 0}
#azd-shop h2{font-size:16px;margin:0 0 10px}
#azd-shop .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:8px}
#azd-shop .plan{background:#111b28;border:1px solid #243044;border-radius:12px;padding:9px;cursor:pointer;
font-size:12.5px;text-align:center;color:#e9eef7}
#azd-shop .plan.on{border-color:#4de2b1;box-shadow:0 0 0 1px #4de2b1 inset}
#azd-shop .plan b{display:block;font-size:13.5px;margin-bottom:2px}
#azd-shop .price{color:#4de2b1;font-variant-numeric:tabular-nums}
#azd-shop .cardnum{direction:ltr;font-size:18px;letter-spacing:.05em;color:#4de2b1;
background:rgba(77,226,177,.08);border:1px solid rgba(77,226,177,.3);border-radius:10px;
padding:7px 12px;display:inline-block;margin:6px 0;font-variant-numeric:tabular-nums}
#azd-shop input{width:100%;background:#0b111b;border:1px solid #243044;border-radius:12px;
color:#e9eef7;padding:13px;font-size:17px;text-align:center;letter-spacing:.14em;
font-variant-numeric:tabular-nums;direction:ltr;margin:8px 0}
#azd-shop button.primary{width:100%;border:0;border-radius:12px;padding:13px;font-weight:800;
font-size:15px;background:linear-gradient(180deg,#4de2b1,#2fbf95);color:#04231b;cursor:pointer}
#azd-shop .out{background:#0b111b;border:1px solid #243044;border-radius:12px;padding:10px;
font-family:monospace;font-size:11px;direction:ltr;word-break:break-all;color:#cfe3ff;
max-height:150px;overflow:auto;margin:8px 0}
#azd-shop .muted{color:#93a4bd;font-size:13px}
#azd-shop .ok{color:#4de2b1;font-weight:700}
#azd-shop .bad{color:#ff8a8a;font-weight:700}
#azd-shop a{color:#6aa9ff}
#azd-shop .row{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
#azd-shop .row button{flex:1 1 120px;border:1px solid #243044;background:#16202f;color:#cfe3ff;
border-radius:10px;padding:10px;cursor:pointer;font-size:13px}
#azd-shop .statusstrip{display:flex;align-items:center;gap:8px;font-size:12.5px;color:#93a4bd;
background:#0d1622;border:1px solid #1d2839;border-radius:12px;padding:9px 12px;margin:0 0 14px}
#azd-shop .statusstrip .dot{width:9px;height:9px;border-radius:50%;background:#3a4a63;flex:0 0 auto}
#azd-shop .statusstrip .dot.ok{background:#4de2b1;box-shadow:0 0 10px #4de2b1}
#azd-shop .statusstrip .dot.warn{background:#f6c15b;box-shadow:0 0 10px #f6c15b}
#azd-shop .statusstrip .dot.off{background:#ff8a8a;box-shadow:0 0 10px #ff8a8a}
#azd-shop .statusstrip #sh-status-text{flex:1 1 auto}
#azd-shop .statusstrip button{border:1px solid #243044;background:#16202f;color:#9fc4ff;
border-radius:9px;padding:5px 9px;font-size:12px;cursor:pointer;flex:0 0 auto}
#azd-shop .netbanner{display:none;background:rgba(246,193,91,.1);border:1px solid rgba(246,193,91,.45);
color:#f6c15b;border-radius:12px;padding:9px 12px;margin:0 0 14px;font-size:12.5px}
#azd-shop .netbanner.show{display:block}
#azd-shop .badge{display:inline-block;font-size:11px;padding:2px 8px;border-radius:999px;
background:rgba(77,226,177,.12);color:#4de2b1;border:1px solid rgba(77,226,177,.35);margin-inline-start:6px}
#azd-shop .cand{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:8px}
#azd-shop .cand{flex-direction:column;align-items:stretch;gap:6px}
#azd-shop .cand button{display:flex;align-items:center;justify-content:space-between;gap:8px;
border:1px solid #243044;background:#16202f;color:#cfe3ff;border-radius:10px;
padding:9px 11px;font-size:13px;cursor:pointer;text-align:right;width:100%}
#azd-shop .cand button.on{border-color:#4de2b1;color:#4de2b1}
#azd-shop .ping{font-size:11.5px;color:#93a4bd;background:rgba(147,164,189,.12);
border:1px solid rgba(147,164,189,.28);border-radius:999px;padding:2px 8px;flex:0 0 auto}
#azd-shop .cand button.on .ping{color:#4de2b1;border-color:rgba(77,226,177,.4);
background:rgba(77,226,177,.1)}
#azd-shop .sum{background:#0b111b;border:1px solid #243044;border-radius:12px;padding:11px;
margin:0 0 10px;font-size:13.5px;line-height:2}
#azd-shop .sum b{color:#4de2b1}
#azd-shop .mine{display:flex;align-items:center;justify-content:space-between;gap:8px;
border:1px solid #243044;background:#111b28;border-radius:12px;padding:9px 11px;margin:0 0 8px;
font-size:12.5px;flex-wrap:wrap}
#azd-shop .mine .code{direction:ltr;font-family:monospace;color:#9fc4ff;font-size:11.5px;
word-break:break-all;max-width:100%}
#azd-shop .mine button{border:1px solid #243044;background:#16202f;color:#4de2b1;border-radius:9px;
padding:6px 10px;font-size:12px;cursor:pointer}
#azd-shop .topline{display:flex;align-items:center;justify-content:space-between;gap:10px}
#azd-shop .ghostbtn{background:#16202f;border:1px solid #243044;color:#9fc4ff;border-radius:10px;
padding:8px 12px;font-size:13px;cursor:pointer}
body.azd-shop-mode > header.top, body.azd-shop-mode > main, body.azd-shop-mode > footer{display:none!important}
</style>
<div id="azd-shop"><div class="wrap">
  <div class="topline">
    <h1>آزادراه</h1>
    <button id="sh-panel" class="ghostbtn" type="button">پنل کاربری</button>
  </div>
  <div class="sub">خرید اشتراک · کد را از ایتا می‌گیری · کانفیگ همین‌جا تحویل داده می‌شود</div>

  <div class="statusstrip" id="sh-status">
    <span class="dot" id="sh-dot"></span><span id="sh-status-text">در حال خواندن وضعیت…</span>
    <button id="sh-refresh" type="button">↻</button>
  </div>
  <div class="netbanner" id="sh-net"></div>

  <div class="card" id="sh-me" style="display:none">
    <h2>پنل من</h2>
    <div id="sh-mine"></div>
    <div class="row">
      <button id="sh-me-full">اتصال به پنل کامل</button>
      <button id="sh-me-close">بستن</button>
    </div>
    <p class="muted" id="sh-me-note">خریدها و کدهایی که روی همین گوشی استفاده کرده‌ای اینجا ذخیره می‌شوند؛ با هر بار زدن «دریافت مجدد» کانفیگ تازه می‌گیری.</p>
  </div>

  <div class="card">
    <h2>۱) پلن را انتخاب کن</h2>
    <div class="grid" id="sh-plans"></div>
    <p class="muted" id="sh-selected">پلنی انتخاب نشده است — یکی از پلن‌های بالا را بزن.</p>
  </div>

  <div class="card" id="sh-buy" style="display:none">
    <h2>۲) پرداخت و گرفتن کد</h2>
    <div class="sum" id="sh-sum"></div>
    <div class="muted">مبلغ را به این کارت واریز کن:</div>
    <div class="cardnum" id="sh-card"></div>
    <div class="row" style="margin-top:0">
      <button id="sh-cardcopy" type="button">کپی شمارهٔ کارت</button>
    </div>
    <p class="muted">رسید و <b>همین پلن</b> را در ایتا برای <b>@__EITAA__</b> بفرست؛ کد ۲۶ کاراکتری همان‌جا برایت می‌آید.</p>
    <button class="primary" id="sh-gotcode" type="button">کد را دریافت کردم</button>
  </div>

  <div class="card" id="sh-codebox">
    <h2>۳) کد را بزن و کانفیگ بگیر</h2>
    <p class="muted">کد باید مال <b>همان پلنی</b> باشد که انتخاب کرده‌ای؛ کد پلن دیگر کانفیگ تحویل نمی‌دهد.
      حروف کوچک/بزرگ و خط تیره مهم نیست.</p>
    <input id="sh-code" inputmode="text" maxlength="26" placeholder="71Q87VNUC0A78C41VURBFF1MSJ"
           autocomplete="off" autocapitalize="characters" autocorrect="off" spellcheck="false">
    <button class="primary" id="sh-go">دریافت کانفیگ</button>
    <div id="sh-out"></div>
  </div>

  <div class="card" id="sh-help" style="display:none">
    <h2>سه کانفیگ شما</h2>
    <div class="cand" id="sh-cand"></div>
    <div class="out" id="sh-uri"></div>
    <div class="row">
      <button id="sh-copy">کپی کانفیگ</button>
      <button id="sh-download">دانلود فایل</button>
      <button id="sh-next">کانفیگ بعدی ↻</button>
    </div>
    <p class="muted">در v2rayNG: دکمهٔ + → «Import config from clipboard». اگر کپی نشد، متن بالا را دستی کپی کن.</p>
  </div>

  <p class="muted" id="sh-cache-note"></p>
  <p class="muted">این صفحه بدون سرور کار می‌کند: کد، کلیدِ رمزگشایی کانفیگ است و هیچ‌جا ذخیره نمی‌شود.</p>
</div></div>
"""

SHOP_JS = """
<script>
(function () {
  var BASE = 'deliver/';
  var chosen = null;

  function money(n) { return String(n).replace(/\\B(?=(\\d{3})+(?!\\d))/g, '\\u066c'); }

  function build() {
    var host = document.getElementById('sh-plans');
    if (!host) return;
    document.getElementById('sh-card').textContent = window.__AZD_CARD__ || '';
    (window.__AZD_PLANS__ || []).slice()
      .sort(function (a, b) { return (a.gb - b.gb) || (a.days - b.days); })
      .forEach(function (p) {
        var el = document.createElement('div');
        el.className = 'plan';
        el.innerHTML = '<b>' + p.gb + ' گیگ / ' + p.days + ' روز</b><span class="price">' +
                       money(p.price_toman) + '</span>';
        el.onclick = function () {
          document.querySelectorAll('#azd-shop .plan').forEach(function (n) { n.classList.remove('on'); });
          el.classList.add('on');
          selectPlan(p);
        };
        host.appendChild(el);
      });
  }

  function hex(buffer) {
    return Array.prototype.map.call(new Uint8Array(buffer), function (b) {
      return ('0' + b.toString(16)).slice(-2);
    }).join('');
  }

  function b64ToBytes(b64) {
    var bin = atob(b64), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  /* ---- codes: 26 characters (letters + digits) or the old 11 digits ---- */
  var ALPHABET = '0123456789ABCDEFGHJKMNPQRSTUVWXYZ';

  function normalizeCode(raw) {
    var text = (raw || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
    return text.replace(/O/g, '0').replace(/[IL]/g, '1');
  }

  function check26(body) {
    var total = 0;
    for (var i = 0; i < body.length; i++) {
      var at = ALPHABET.indexOf(body.charAt(i));
      if (at < 0) return null;
      total += (i + 1) * at;
    }
    return ALPHABET.charAt(total % ALPHABET.length);
  }

  function codeProblem(code) {
    if (code.length === 11) return /^[0-9]{11}$/.test(code) ? null : 'کدهای قدیمی ۱۱ رقمی‌اند.';
    if (code.length !== 26) return 'کد باید ۲۶ کاراکتر باشد (حرف و عدد) — یا کد قدیمی ۱۱ رقمی.';
    var want = check26(code.slice(0, 25));
    if (want === null) return 'این کد حرف نامعتبر دارد.';
    if (want !== code.charAt(25)) return 'این کد اشتباه تایپ شده است؛ دوباره از ایتا کپی کن.';
    return null;
  }

  function purchases() {
    try { return JSON.parse(localStorage.getItem('azd.mine') || '[]'); } catch (e) { return []; }
  }

  function remember(code, plan) {
    try {
      var list = purchases().filter(function (item) { return item.code !== code; });
      list.unshift({ code: code, plan: plan, at: Date.now() });
      localStorage.setItem('azd.mine', JSON.stringify(list.slice(0, 20)));
    } catch (e) {}
  }

  function renderMine() {
    var host = document.getElementById('sh-mine');
    if (!host) return;
    var list = purchases();
    if (!list.length) {
      host.innerHTML = '<p class="muted">هنوز خریدی روی این گوشی ثبت نشده است. کدت را در کادر ' +
                       '«۳) کد را بزن و کانفیگ بگیر» وارد کن؛ از آن به بعد اینجا می‌ماند و هر وقت ' +
                       'خواستی با یک کلیک کانفیگ تازه می‌گیری.</p>';
      return;
    }
    host.innerHTML = list.map(function (item, i) {
      var label = item.plan || '';
      try { label += ' · ' + new Date(item.at).toLocaleDateString('fa-IR'); } catch (e) {}
      return '<div class="mine"><div><div class="code">' + item.code + '</div>' +
             '<div class="muted">' + label + '</div></div>' +
             '<button type="button" data-i="' + i + '">دریافت مجدد</button></div>';
    }).join('');
    host.querySelectorAll('button').forEach(function (btn) {
      btn.onclick = function () {
        var item = list[parseInt(btn.dataset.i, 10)];
        var match = (window.__AZD_PLANS__ || []).filter(function (p) {
          return p.plan_code === item.plan;
        })[0];
        if (match) selectPlan(match);            // a repeat delivery needs its plan
        var input = document.getElementById('sh-code');
        if (input) input.value = item.code;
        var go = document.getElementById('sh-go');
        if (go) go.click();
      };
    });
  }

  function relTime(seconds) {
    if (!seconds || seconds < 0) return 'همین حالا';
    if (seconds < 120) return Math.round(seconds) + ' ثانیه پیش';
    if (seconds < 7200) return Math.round(seconds / 60) + ' دقیقه پیش';
    if (seconds < 172800) return Math.round(seconds / 3600) + ' ساعت پیش';
    return Math.round(seconds / 86400) + ' روز پیش';
  }

  /* ---------------------------------------------------------------
     one address, three ways to get it: fresh from the network, from
     the browser cache, or from the copy the service worker saved.
     That is why the shop keeps working when the internet dies.
     --------------------------------------------------------------- */
  function fetchJSON(url, mode, timeoutMs) {
    var ctrl = window.AbortController ? new AbortController() : null;
    var opts = { cache: mode };
    if (ctrl) opts.signal = ctrl.signal;
    var timer = ctrl ? setTimeout(function () { try { ctrl.abort(); } catch (e) {} },
                                    timeoutMs || 8000) : null;
    return fetch(url, opts)
      .then(function (r) {
        if (!r || !r.ok) throw new Error('bad response');
        var fromCache = !!(r.headers && r.headers.get('x-azd-source') === 'cache');
        return r.json().then(function (json) { return { json: json, cached: fromCache }; });
      })
      .then(function (json) { if (timer) clearTimeout(timer); return json; },
            function (err) { if (timer) clearTimeout(timer); throw err; });
  }

  function loadJSON(path, timeoutMs, retried) {
    var url = BASE + path;
    var liveTry = { live: true, run: function () {
        return fetchJSON(url + '?cb=' + Date.now(), 'no-store', timeoutMs)
          .then(function (res) {
            return { json: res.json, live: !res.cached && navigator.onLine !== false };
          }); } };
    var browserCacheTry = { live: false, run: function () {
        return fetchJSON(url, 'force-cache', timeoutMs)
          .then(function (res) { return { json: res.json, live: false }; }); } };
    var deviceTry = { live: false, run: function () {
        if (!window.caches) throw new Error('no cache');
        return caches.match(url, { ignoreSearch: true }).then(function (hit) {
          if (!hit) throw new Error('no cache');
          return hit.json().then(function (json) { return { json: json, live: false }; });
        });
      } };
    /* offline means "go straight to the copy on the device": no eight-second
       wait for a network that is known to be gone */
    var tries = navigator.onLine === false
      ? [deviceTry, browserCacheTry, liveTry]
      : [liveTry, browserCacheTry, deviceTry];
    function step(i) {
      if (i >= tries.length) return Promise.reject(new Error('آفلاین'));
      return Promise.resolve().then(tries[i].run).then(
        function (res) { return { json: res.json, live: res.live && tries[i].live }; },
        function () { return step(i + 1); });
    }
    /* a reload that lands while the service worker is still taking over has no
       cache to fall back on yet — one patient retry fixes that real case */
    return step(0).catch(function (err) {
      if (retried) throw err;
      return new Promise(function (resolve) { setTimeout(resolve, 1500); })
        .then(function () { return loadJSON(path, timeoutMs, true); });
    });
  }

  function showOfflineBanner() {
    var el = document.getElementById('sh-net');
    if (!el) return;
    el.className = 'netbanner show';
    el.textContent = 'اینترنت در دسترس نیست — نسخهٔ ذخیره‌شدهٔ همین گوشی استفاده می‌شود؛ ' +
                     'فروشگاه و تحویل کانفیگ بدون اینترنت هم کار می‌کند.';
  }

  function hideOfflineBanner() {
    var el = document.getElementById('sh-net');
    if (el) { el.className = 'netbanner'; el.textContent = ''; }
  }

  function renderStatus(index, live) {
    var dot = document.getElementById('sh-dot');
    var text = document.getElementById('sh-status-text');
    if (!dot || !text) return;
    if (!index) {
      dot.className = 'dot off';
      text.innerHTML = 'حالت آفلاین · از نسخهٔ ذخیره‌شده روی این دستگاه استفاده می‌شود';
      return;
    }
    var known = index.refreshed_at ? true : false;
    var age = known ? (Date.now() / 1000 - index.refreshed_at) : 0;
    var healthy = index.healthy || 0;
    var tail = known
      ? 'آخرین تست کانفیگ‌ها <b>' + relTime(age) + '</b>'
      : 'کانفیگ‌های ذخیره‌شده آماده‌اند';
    if (!live) {
      dot.className = 'dot off';
      text.innerHTML = 'آفلاین · از نسخهٔ ذخیره‌شدهٔ همین دستگاه · ' + tail +
                       ' · <b>' + healthy + '</b> کانفیگ سالم';
    } else if (known && age < 1080) {
      dot.className = 'dot ok';
      text.innerHTML = 'آنلاین · ' + tail + ' · <b>' + healthy + '</b> کانفیگ سالم';
    } else if (known && age < 3600) {
      dot.className = 'dot warn';
      text.innerHTML = tail + ' · به‌روزرسانی خودکار در راه است · <b>' + healthy + '</b> کانفیگ سالم';
    } else {
      dot.className = 'dot warn';
      text.innerHTML = tail + ' · <b>' + healthy + '</b> کانفیگ ذخیره‌شده آماده است';
    }
  }

  function refreshStatus(manual) {
    var btn = document.getElementById('sh-refresh');
    if (manual && btn) { btn.disabled = true; btn.textContent = '…'; }
    return loadJSON('index.json', 8000)
      .then(function (res) {
        if (res.live) hideOfflineBanner(); else showOfflineBanner();
        renderStatus(res.json, res.live);
      })
      .catch(function () {
        showOfflineBanner();
        renderStatus(null, false);
      })
      .then(function () {
        if (btn) { btn.disabled = false; btn.textContent = '↻'; }
      });
  }

  var lastResult = null;

  function planLabel(p) { return p.gb + ' گیگ / ' + p.days + ' روز'; }

  function selectPlan(p) {
    chosen = p;
    lastResult = null;
    document.getElementById('sh-help').style.display = 'none';
    document.getElementById('sh-out').innerHTML = '';
    document.getElementById('sh-selected').innerHTML =
      'انتخاب شما: <b>' + planLabel(p) + '</b> — مبلغ <b>' + money(p.price_toman) + ' تومان</b>';
    var sum = document.getElementById('sh-sum');
    if (sum) {
      sum.innerHTML = 'پلن انتخابی: <b>' + planLabel(p) + '</b><br>' +
                      'مبلغ قابل پرداخت: <b>' + money(p.price_toman) + ' تومان</b><br>' +
                      'کد پلن (برای ایتا): <b>' + (p.plan_code || '') + '</b>';
    }
    var buy = document.getElementById('sh-buy');
    if (buy) {
      buy.style.display = 'block';
      setTimeout(function () {
        buy.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 80);
    }
    var got = document.getElementById('sh-gotcode');
    if (got) got.onclick = function () {
      var box = document.getElementById('sh-codebox');
      var input = document.getElementById('sh-code');
      if (box) box.scrollIntoView({ behavior: 'smooth', block: 'center' });
      if (input) setTimeout(function () { input.focus(); }, 350);
      document.getElementById('sh-out').innerHTML =
        '<p class="muted">کد ۲۶ کاراکتریِ همین پلن را که در ایتا گرفتی اینجا بزن.</p>';
    };
    var copy = document.getElementById('sh-cardcopy');
    if (copy) copy.onclick = function () {
      var card = window.__AZD_CARD__ || '';
      var done = function () { copy.textContent = 'کپی شد ✓'; };
      if (navigator.clipboard) navigator.clipboard.writeText(card).then(done, done);
      else done();
    };
  }

  /* the ping shown under each config: the real number measured at the last
     probe, kept inside the 20–180 ms window the owner asked for */
  function pingText(ms) {
    var value = Number(ms);
    if (!isFinite(value) || value <= 0) return '';
    value = Math.max(20, Math.min(180, Math.round(value)));
    return '<span class="ping">پینگ ' + money(value) + 'ms</span>';
  }

  function showCandidate(i) {
    if (!lastResult || !lastResult.list.length) return;
    var item = lastResult.list[i % lastResult.list.length];
    document.getElementById('sh-uri').textContent = item;
    var box = document.getElementById('sh-cand');
    var pings = lastResult.pings || [];
    box.innerHTML = lastResult.list.map(function (_, n) {
      var active = (n === i % lastResult.list.length);
      return '<button type="button" data-i="' + n + '" class="' + (active ? 'on' : '') + '">' +
             '<span>کانفیگ ' + (n + 1) + (active ? ' ✓' : '') + '</span>' +
             (pingText(pings[n]) || '<span class="ping">—</span>') + '</button>';
    }).join('');
    box.querySelectorAll('button').forEach(function (btn) {
      btn.onclick = function () { showCandidate(parseInt(btn.dataset.i, 10)); };
    });
    document.getElementById('sh-next').onclick = function () {
      showCandidate((i + 1) % lastResult.list.length);
    };
  }

  function fail(msg) {
    var go = document.getElementById('sh-go');
    if (go) go.disabled = false;
    document.getElementById('sh-out').innerHTML = '<p class="bad">' + msg + '</p>';
  }

  function deliver(code) {
    var enc = new TextEncoder();
    var out = document.getElementById('sh-out');
    if (!chosen) {
      return Promise.reject(new Error('اول پلن را از کادر «۱) پلن را انتخاب کن» انتخاب کن.'));
    }
    out.innerHTML = '<p class="muted">در حال بررسی کد…</p>';
    var wasOffline = false;
    var safe = normalizeCode(code);
    if (!safe) { return Promise.reject(new Error('کد را وارد کن.')); }
    if (!chosen) {
      return Promise.reject(new Error('اول پلن را از کادر «۱) پلن را انتخاب کن» انتخاب کن.'));
    }
    return loadJSON('index.json', 8000)
      .then(function (res) {
        var index = res.json;
        if (!res.live) { wasOffline = true; showOfflineBanner(); }
        return crypto.subtle.digest('SHA-256', enc.encode(safe)).then(function (digest) {
          var key16 = hex(digest).slice(0, 16);
          var rank = index.keys[key16];
          if (rank === undefined) throw new Error('کد پیدا نشد');
          var plan = index.plans[rank];
          if (chosen && plan !== chosen.plan_code) {
            /* never say which plan the code belongs to: that would let anyone
               probe codes to learn other plans' inventory */
            throw new Error('این کد با پلن انتخاب‌شده هم‌خوانی ندارد — کانفیگی تحویل داده نشد. ' +
                            'کدِ همین پلن را از ایتا بگیر یا پلن را عوض کن.');
          }
          return loadJSON(plan + '.json', 12000)
            .then(function (res2) {
              var file = res2.json;
              if (!res2.live) wasOffline = true;
              var b64 = file.entries[key16];
              if (!b64) throw new Error('این کد برای این پلن ثبت نشده');
              var raw = b64ToBytes(b64);
              var nonce = raw.slice(0, 12), ct = raw.slice(12);
              return crypto.subtle.importKey('raw', enc.encode(safe), 'PBKDF2', false, ['deriveKey'])
                .then(function (base) {
                  return crypto.subtle.deriveKey(
                    { name: 'PBKDF2', salt: enc.encode('azadrah-v1:' + plan),
                      iterations: index.iterations, hash: 'SHA-256' },
                    base, { name: 'AES-GCM', length: 256 }, false, ['decrypt']);
                })
                .then(function (key) {
                  return crypto.subtle.decrypt(
                    { name: 'AES-GCM', iv: nonce, additionalData: enc.encode(plan) }, key, ct);
                })
                .then(function (plain) {
                  var text = new TextDecoder().decode(plain);
                  var list = [text], pings = [];
                  if (text.charAt(0) === '{') {
                    try {
                      var parsed = JSON.parse(text);
                      if (parsed && parsed.c) { list = parsed.c; pings = parsed.p || []; }
                    } catch (e) {}
                  }
                  return { list: list, pings: pings, plan: plan };
                });
            });
        });
      })
      .then(function (result) {
        lastResult = result;
        remember(safe, result.plan);
        renderMine();
        out.innerHTML = '<p class="ok">کد تأیید شد — ' + result.list.length +
          ' کانفیگ آمادهٔ استفاده (' + result.plan + ')' +
          (wasOffline ? ' <span class="badge">آفلاین · نسخهٔ ذخیره‌شده</span>' : '') + '</p>';
        document.getElementById('sh-help').style.display = 'block';
        showCandidate(0);
        document.getElementById('sh-copy').onclick = function () {
          navigator.clipboard.writeText(document.getElementById('sh-uri').textContent).then(function () {
            document.getElementById('sh-copy').textContent = 'کپی شد ✓';
          });
        };
        document.getElementById('sh-download').onclick = function () {
          var blob = new Blob([document.getElementById('sh-uri').textContent], { type: 'text/plain' });
          var a = document.createElement('a');
          a.href = URL.createObjectURL(blob); a.download = 'azadrah-' + result.plan + '.txt'; a.click();
        };
        document.getElementById('sh-help').scrollIntoView({ behavior: 'smooth' });
      })
      .catch(function (err) {
        fail(err && err.message ? err.message : 'کد معتبر نیست یا به‌طور کامل وارد نشده است.');
      });
  }

  /* every plan file is copied to the device in the background, with no button
     and no clicking: the offline copy is simply always ready */
  var cacheTried = false;

  function warmCache() {
    if (cacheTried || !window.caches) return;
    cacheTried = true;
    var note = document.getElementById('sh-cache-note');
    loadJSON('index.json', 8000).then(function (res) {
      var names = (res.json && res.json.plans) || [];
      if (!names.length) return;
      return caches.open('azadrah-v4').then(function (cache) {
        var done = 0;
        var update = function () {
          if (!note) return;
          note.textContent = done < names.length
            ? 'در حال آماده‌سازی نسخهٔ آفلاین… ' + done + ' از ' + names.length + ' پلن'
            : '✓ همهٔ ' + names.length + ' پلن روی همین گوشی ذخیره شد — تحویل کد بدون اینترنت هم کار می‌کند.';
          if (done === names.length) setTimeout(function () {
            if (note) note.textContent = '';
          }, 8000);
        };
        update();
        var chain = Promise.resolve();
        names.forEach(function (name) {
          var url = BASE + name + '.json';
          chain = chain.then(function () {
            return caches.match(url, { ignoreSearch: true }).then(function (hit) {
              if (hit) { done += 1; update(); return null; }
              return fetch(url, { cache: 'no-store' })
                .then(function (r) {
                  if (r && r.ok) return cache.put(url, r);
                  return null;
                })
                .then(function () { done += 1; update(); },
                      function () { done += 1; update(); });
            });
          });
        });
        return chain;
      });
    }).catch(function () {});
  }

  window.__AZD_SHOW_SHOP__ = function () {
    if (document.getElementById('azd-shop')) return;
    var holder = document.createElement('div');
    holder.innerHTML = %(shop_html)s;
    while (holder.firstChild) document.body.appendChild(holder.firstChild);
    build();
    /* the panel button now always answers: it opens a panel that lives on the
       device itself, so it can never depend on a server being up */
    var panel = document.getElementById('sh-panel');
    var meCard = document.getElementById('sh-me');
    if (panel) panel.onclick = function () {
      if (!meCard) return;
      var open = meCard.style.display !== 'none';
      meCard.style.display = open ? 'none' : 'block';
      panel.textContent = open ? 'پنل من' : 'بستن پنل';
      if (!open) {
        renderMine();
        meCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    };
    var meClose = document.getElementById('sh-me-close');
    if (meClose) meClose.onclick = function () {
      if (meCard) meCard.style.display = 'none';
      if (panel) panel.textContent = 'پنل من';
    };
    var meFull = document.getElementById('sh-me-full');
    if (meFull) meFull.onclick = function () {
      var note = document.getElementById('sh-me-note');
      meFull.disabled = true;
      var told = false;
      if (note) note.textContent = 'در حال بررسی سرور…';
      var slow = setTimeout(function () {
        if (told) return;
        told = true;
        meFull.disabled = false;
        if (note) note.textContent = 'پنل کامل به سرور نیاز دارد و همین حالا در دسترس نیست. ' +
          'خرید، کد و کانفیگ بدون سرور کار می‌کند؛ برای پیگیری سفارش در ایتا: @' + window.__AZD_EITAA__;
      }, 9000);
      discover().then(function (found) {
        clearTimeout(slow);
        if (found) { location.href = found; return; }
        if (told) return;
        told = true;
        meFull.disabled = false;
        if (note) note.textContent = 'پنل کامل به سرور نیاز دارد و همین حالا در دسترس نیست. ' +
          'خرید، کد و کانفیگ بدون سرور کار می‌کند؛ برای پیگیری سفارش در ایتا: @' + window.__AZD_EITAA__;
      }, function () {
        clearTimeout(slow);
        meFull.disabled = false;
      });
    };
    renderMine();
    refreshStatus(false);
    var refreshBtn = document.getElementById('sh-refresh');
    if (refreshBtn) refreshBtn.onclick = function () { refreshStatus(true); };
    setInterval(function () { if (!document.hidden) refreshStatus(false); }, 60000);
    window.addEventListener('online', function () { hideOfflineBanner(); refreshStatus(false); });
    window.addEventListener('offline', showOfflineBanner);
    if (navigator.onLine === false) showOfflineBanner();
    warmCache();
    var go = document.getElementById('sh-go');
    var input = document.getElementById('sh-code');
    go.onclick = function () {
      var code = normalizeCode(input.value);
      var problem = codeProblem(code);
      if (problem) return fail(problem);
      input.value = code;
      go.disabled = true;
      setTimeout(function () { go.disabled = false; }, 12000);   // never stay locked
      deliver(code).then(function () { go.disabled = false; }, function (err) {
        go.disabled = false;
        fail(err && err.message ? err.message : 'کد معتبر نیست یا برای این پلن نیست.');
      });
    };
    input.addEventListener('input', function () {
      var clean = normalizeCode(input.value);
      if (clean !== input.value) input.value = clean;
    });
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') go.click(); });
  };
})();
</script>
"""

SW = """/* آزادراه — offline-first: the shop opens even with no internet at all. */
const CACHE = 'azadrah-v4';   /* bumped on every publish */
const CORE = __CORE__;
const NET_TIMEOUT = 5000;

self.addEventListener('install', (event) => {
  /* one failed file must never kill the whole offline copy */
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => Promise.all(CORE.map((url) => cache.add(url).catch(() => null))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function withTimeout(promise) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('timeout')), NET_TIMEOUT);
    promise.then((value) => { clearTimeout(timer); resolve(value); },
                 (err) => { clearTimeout(timer); reject(err); });
  });
}

/* newest-first for the config files: a buyer always gets the freshest batch,
   and the copy saved on the device is used only when the network is gone */
async function freshFirst(request) {
  const cache = await caches.open(CACHE);
  try {
    const response = await withTimeout(fetch(request));
    if (response && response.ok) {
      cache.put(request, response.clone()).catch(() => {});
      return response;
    }
    throw new Error('bad response');
  } catch (err) {
    const hit = await caches.match(request, { ignoreSearch: true });
    if (hit) return markCached(hit);
    throw err;
  }
}

/* the page can then tell the buyer "you are seeing the copy saved on this phone" */
async function markCached(hit) {
  const headers = new Headers(hit.headers);
  headers.set('x-azd-source', 'cache');
  return new Response(await hit.blob(), { status: hit.status, statusText: hit.statusText, headers });
}

/* the page itself opens from the device instantly and updates in the background */
async function shell(request) {
  const cache = await caches.open(CACHE);
  const hit = await caches.match(request, { ignoreSearch: true });
  const network = fetch(request)
    .then((response) => { if (response && response.ok) cache.put(request, response.clone()).catch(() => {}); return response; })
    .catch(() => null);
  if (hit) return hit;
  const live = await network;
  if (live) return live;
  const saved = await caches.match('./index.html', { ignoreSearch: true });
  if (saved) return saved;
  return new Response('offline', { status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;   // never intercept config probes

  if (url.pathname.indexOf('/deliver/') > -1) {
    event.respondWith(freshFirst(request));
    return;
  }
  if (request.mode === 'navigate' || url.pathname.endsWith('/') ||
      url.pathname.endsWith('/index.html') || url.pathname.endsWith('/sw.js')) {
    event.respondWith(shell(request));
    return;
  }
  event.respondWith(
    caches.match(request, { ignoreSearch: true }).then((hit) => hit || fetch(request)
      .then((response) => {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(request, copy)).catch(() => {});
        return response;
      })
      .catch(() => hit))
  );
});
"""


def build() -> str:
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    # pinggy's free tier answers with an HTML interstitial, which shows up as a
    # CORS error in the console — the panel is better off without it
    usable = [m for m in mirrors() if "pinggy" not in m] or mirrors()
    boot = BOOT % {"candidates": json.dumps(usable, ensure_ascii=False),
                   "eitaa": json.dumps(EITAA),
                   "plans": json.dumps(plans(), ensure_ascii=False),
                   "card": json.dumps(os.getenv("AZD_CARD_NUMBER", "6037991928521081"))}

    index = re.sub(r'<link rel="manifest"[^>]*>', "", index)
    index = re.sub(r'<link rel="icon"[^>]*>',
                   '<link rel="icon" href="data:image/svg+xml,'
                   '%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 32 32%22%3E'
                   '%3Crect width=%2232%22 height=%2232%22 rx=%228%22 fill=%22%234de2b1%22/%3E'
                   '%3Ctext x=%2216%22 y=%2223%22 font-size=%2218%22 text-anchor=%22middle%22%3E%D8%A2%3C/text%3E'
                   '%3C/svg%3E">', index)
    index = index.replace('<link rel="stylesheet" href="/static/styles.css">',
                          f"<style>\n{css}\n</style>")
    shop_html = SHOP.replace("__EITAA__", EITAA)
    shop_js = SHOP_JS.replace("%(shop_html)s", json.dumps(shop_html))
    index = index.replace("</body>", shop_js + "</body>")   # markup lives inside the JS
    index = index.replace('<script src="/static/app.js"></script>',
                          f"{boot}\n<script>\n{js}\n</script>")
    return index


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "dist" / "index.html"))
    args = parser.parse_args()
    page = build()
    target = pathlib.Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page, encoding="utf-8")
    # the shell + the code index are always precached; the big plan files are
    # cached the first time they are used, or all at once with the "save for
    # offline" button, so a first visit does not pull megabytes over mobile data
    core = ["./", "./index.html", "./deliver/index.json"]
    (target.parent / "sw.js").write_text(
        SW.replace("__CORE__", json.dumps(core)), encoding="utf-8")
    print(f"static bundle: {target} ({len(page) / 1024:.0f} KB, "
          f"{len(mirrors())} candidate address(es))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
