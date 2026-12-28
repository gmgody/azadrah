"""The permanent storefront that lives on deed.page.

Static hosting cannot run the shop (accounts, orders, 11-digit codes and the
config inventory all need the server), so this page does the next best thing:
it is a *full storefront* — every one of the 28 plans, the real prices, the
payment card, the Eitaa contact, and a one-tap door that finds a tunnel which is
answering **right now**. It is rewritten whenever the live list changes, so the
address in the buyer's hands never dies: https://azadrah.deed.page
"""
from __future__ import annotations

import html
import json
import time


def _toman(value: int) -> str:
    return f"{value:,}".replace(",", "٬")


def _plan_rows(plans: list[dict]) -> str:
    rows = []
    for plan in sorted(plans, key=lambda p: (p.get("gb", 0), p.get("days", 0))):
        gb = plan.get("gb")
        days = plan.get("days")
        price = plan.get("price_toman")
        if gb is None or days is None or price is None:
            continue
        per_gb = price / gb if gb else 0
        rows.append(
            "<tr>"
            f"<td>{gb} گیگ</td><td>{days} روز</td>"
            f"<td class=\"num\">{_toman(int(price))}</td>"
            f"<td class=\"num muted\">{_toman(int(per_gb))}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def render(mirrors: list[str], plans: list[dict], *, card: str, eitaa: str,
           telegraph: str = "", offline: bool = False, config_uri: str = "",
           order_ref: str = "", code: str = "") -> str:
    stamp = time.strftime("%Y-%m-%d %H:%M")
    primary = mirrors[0] if mirrors else ""
    candidates = json.dumps(mirrors, ensure_ascii=False)
    baked = "\n".join(
        f'<li><a href="{html.escape(url)}" rel="noopener" dir="ltr">{html.escape(url)}</a></li>'
        for url in mirrors) or "<li>الان آدرسی ثبت نشده — چند دقیقه بعد دوباره سر بزن.</li>"

    offline_card = ""
    if offline:
        delivered = ""
        if config_uri:
            delivered = (
                '<div class="card"><h2>کانفیگ شما (این نسخه آفلاین است)</h2>'
                f'<p class="muted" style="font-size:13px">سفارش '
                f'<b dir="ltr">{html.escape(order_ref)}</b>'
                + (f' · کد <b dir="ltr">{html.escape(code)}</b>' if code else "")
                + '</p>'
                '<textarea readonly rows="7" style="width:100%;direction:ltr;font-size:11px;'
                'background:#0b111b;color:#cfe3ff;border:1px solid #243044;border-radius:10px;'
                'padding:10px;font-family:monospace">'
                f'{html.escape(config_uri)}</textarea>'
                '<ol><li>برنامه v2rayNG را باز کن.</li><li>دکمهٔ + بالا → «Import config from clipboard».</li>'
                '<li>اگر کپی نشد، متن بالا را انتخاب و کپی کن.</li></ol></div>'
            )
        offline_card = (
            delivered +
            '<div class="card limits"><b>نسخهٔ آفلاین:</b> این فایل بدون اینترنت باز می‌شود و '
            'می‌توانی آن را در ایتا نگه داری. تعرفه‌ها و مراحل خرید همین‌جا هست؛ برای خرید یا '
            'پشتیبانی در ایتا پیام بده.</div>'
        )

    return f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>آزادراه — فروشگاه اشتراک</title>
<style>
:root{{--bg:#070b12;--card:#0f1520;--line:#243044;--ink:#e9eef7;--muted:#93a4bd;
--ok:#4de2b1;--warn:#ffd479;--accent:#6aa9ff}}
*{{box-sizing:border-box}}
body{{margin:0;background:radial-gradient(1200px 600px at 80% -10%,#11273a 0%,var(--bg) 62%);
color:var(--ink);font-family:Vazirmatn,"Segoe UI",Tahoma,system-ui,sans-serif;line-height:1.9}}
main{{max-width:760px;margin:0 auto;padding:26px 16px 60px}}
header{{display:flex;align-items:center;gap:10px;margin-bottom:6px}}
.logo{{width:38px;height:38px;border-radius:12px;background:linear-gradient(145deg,#4de2b1,#2f8fdd);
display:grid;place-items:center;font-weight:800;color:#04231b}}
h1{{font-size:22px;margin:0}}
.sub{{color:var(--muted);font-size:13.5px;margin:2px 0 20px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:16px;margin:14px 0}}
h2{{font-size:16px;margin:0 0 10px}}
.go{{display:block;text-align:center;text-decoration:none;border-radius:13px;padding:14px;
font-weight:800;font-size:16px;background:linear-gradient(180deg,#4de2b1,#2fbf95);color:#04231b;
margin:10px 0}}
.go.wait{{background:#1b2739;color:var(--muted)}}
.alt{{display:inline-block;margin-inline-end:8px;background:#16202f;border:1px solid var(--line);
color:var(--accent);text-decoration:none;border-radius:10px;padding:7px 11px;font-size:13px}}
ul,ol{{padding-inline-start:20px;color:var(--muted);font-size:14px;margin:8px 0}}
li{{margin:4px 0}}
li a{{color:var(--accent);word-break:break-all}}
table{{width:100%;border-collapse:collapse;font-size:13.5px}}
th,td{{padding:7px 6px;border-bottom:1px solid var(--line);text-align:right}}
th{{color:var(--muted);font-weight:600;font-size:12.5px}}
.num{{font-variant-numeric:tabular-nums;direction:ltr;text-align:left}}
.muted{{color:var(--muted)}}
.card-num{{display:inline-block;direction:ltr;font-size:19px;letter-spacing:.06em;
font-variant-numeric:tabular-nums;color:var(--ok);background:rgba(77,226,177,.08);
border:1px solid rgba(77,226,177,.3);border-radius:10px;padding:7px 12px;margin:6px 0}}
.state{{display:flex;gap:8px;align-items:center;font-size:13px;color:var(--muted);flex-wrap:wrap}}
.dot{{width:9px;height:9px;border-radius:50%;background:#3a4a63;display:inline-block}}
.dot.ok{{background:var(--ok)}}
.dot.bad{{background:#ff6b6b}}
.limits{{border-color:rgba(255,212,121,.35);background:rgba(255,212,121,.07);color:#f0d9a3;font-size:13px}}
footer{{color:var(--muted);font-size:12px;text-align:center;margin-top:24px}}
.badge{{display:inline-block;font-size:11px;color:var(--muted);border:1px solid var(--line);
border-radius:999px;padding:2px 9px;margin-inline-start:6px}}
@media(max-width:420px){{h1{{font-size:19px}}table{{font-size:12.5px}}}}
</style>
</head>
<body>
<main>
  <header>
    <div class="logo">آ</div>
    <div><h1>آزادراه</h1>
      <div class="sub">اشتراک پرسرعت · کد یک‌بارمصرف · تحویل خودکار کانفیگ</div></div>
  </header>

  <div class="card" id="online-card">
    <h2>ورود به فروشگاه</h2>
    <a id="enter" class="go wait" href="{html.escape(primary)}" rel="noopener">
      در حال پیدا کردن سریع‌ترین آدرس زنده…
    </a>
    <div class="state" id="state">
      <span class="dot" id="dot"></span><span id="say">بررسی آدرس‌ها…</span>
      <button id="again" class="alt" type="button">بررسی مجدد</button>
    </div>
    <p class="muted" style="font-size:13px;margin:10px 0 0">
      اگر «Error 1033» دیدی یعنی آن آدرس همان لحظه عوض شده — همین دکمه همیشه
      یکی از آدرس‌های سالم را باز می‌کند.
    </p>
  </div>
  {offline_card}

  <div class="card">
    <h2>تعرفه‌ها (تومان)</h2>
    <table>
      <thead><tr><th>حجم</th><th>مدت</th><th class="num">قیمت</th><th class="num">هر گیگ</th></tr></thead>
      <tbody>
{_plan_rows(plans)}
      </tbody>
    </table>
    <p class="muted" style="font-size:12.5px;margin:8px 0 0">۲۸ ترکیب ۲ تا ۱۰۰ گیگ و ۱ تا ۳۰ روز.</p>
  </div>

  <div class="card">
    <h2>چطور بخرم؟</h2>
    <ol>
      <li>وارد فروشگاه شو و ثبت‌نام کن — بدون ایمیل و بدون شماره، یک حساب برای هر دستگاه.</li>
      <li>حجم و مدت را انتخاب کن و مبلغ را به این کارت واریز کن:
        <div class="card-num">{html.escape(card)}</div></li>
      <li>رسید و شمارهٔ سفارش را در ایتا <b>@{html.escape(eitaa)}</b> بفرست و کد ۱۱ رقمی بگیر.</li>
      <li>کد را در کارت سفارش بزن؛ کانفیگ همان لحظه تحویل داده می‌شود — کپی کن و در v2rayNG وارد کن.</li>
    </ol>
  </div>

  <div class="card">
    <h2>آدرس‌های زنده (ذخیرهٔ این صفحه کافی است)</h2>
    <ul>
{baked}
    </ul>
    <p class="muted" style="font-size:12.5px;margin:8px 0 0">آخرین به‌روزرسانی این صفحه: {stamp} (UTC)</p>
  </div>

  <div class="card limits">
    <b>صادقانه:</b> هیچ سرویس رایگانی «همیشه بدون خطا» را تضمین نمی‌کند. این صفحه آدرس‌های
    سالمِ همان لحظه را نشان می‌دهد و خودکار به‌روز می‌شود؛ ولی اگر همهٔ آدرس‌ها خواب بودند،
    کد و پشتیبانی از راه ایتا در دسترس است. تحویل کانفیگ فقط بعد از تست واقعی اتصال انجام می‌شود.
  </div>

  <footer>آزادراه · پیکربندی خودکار · {stamp}</footer>
</main>
<script>
(function () {{
  var candidates = {candidates};
  var enter = document.getElementById('enter');
  var dot = document.getElementById('dot');
  var say = document.getElementById('say');

  function probe(url, ms) {{
    var ctrl = ('AbortController' in window) ? new AbortController() : null;
    var timer = setTimeout(function () {{ if (ctrl) ctrl.abort(); }}, ms);
    return fetch(url + '/api/health?cb=' + Date.now(), {{
      mode: 'no-cors', cache: 'no-store',
      signal: ctrl ? ctrl.signal : undefined
    }}).then(function () {{ clearTimeout(timer); return url; }})
      .catch(function () {{ clearTimeout(timer); return null; }});
  }}

  function check() {{
    if (!candidates.length) {{
      enter.className = 'go wait';
      enter.textContent = 'آدرس زنده‌ای پیدا نشد — چند دقیقه بعد دوباره امتحان کن';
      say.textContent = 'به ایتا پیام بده تا آدرس تازه بگیر';
      return;
    }}
    enter.className = 'go wait';
    enter.textContent = 'در حال آزمودن ' + candidates.length + ' آدرس…';
    say.textContent = 'هر آدرس حداکثر ۵ ثانیه آزموده می‌شود';
    var done = false;
    candidates.forEach(function (url) {{
      probe(url, 5000).then(function (ok) {{
        if (done || !ok) return;
        done = true;
        enter.className = 'go';
        enter.href = ok;
        enter.textContent = 'ورود به فروشگاه';
        dot.className = 'dot ok';
        say.textContent = 'یک آدرس سالم پیدا شد';
      }});
    }});
    setTimeout(function () {{
      if (done) return;
      enter.className = 'go';
      enter.href = candidates[0];
      enter.textContent = 'تلاش برای ورود ( ممکن است آدرس تازه عوض شده باشد )';
      dot.className = 'dot bad';
      say.textContent = 'هیچ آدرسی جواب نداد؛ آدرس تازه در ایتا @{eitaa}';
    }}, 6500);
  }}

  var offline = {str(offline).lower()};
  if (offline) {{
    document.getElementById('online-card').style.display = 'none';
  }} else {{
    document.getElementById('again').addEventListener('click', check);
    check();
  }}
}})();
</script>
</body>
</html>
"""
