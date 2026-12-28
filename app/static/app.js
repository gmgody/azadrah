"use strict";

/* ------------------------------------------------------------------ state */
const S = {
  fp: "",
  boot: null,
  plans: null,
  user: null,
  plan: null,
  volume: null,
  duration: null,
  thread: [],
};

const $ = (sel) => document.querySelector(sel);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};

function toast(message) {
  const box = $("#toast");
  box.textContent = message;
  box.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => box.classList.remove("show"), 2600);
}

async function copyText(text, label) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (err) {
    const area = el("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  toast((label || "کپی شد") + " ✓");
}

/* -------------------------------------------------------------------- api */
async function api(path, options = {}) {
  const opts = { credentials: "include", headers: {}, ...options };
  if (opts.body && typeof opts.body !== "string") {
    opts.headers["content-type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, opts);
  const type = res.headers.get("content-type") || "";
  const data = type.includes("json") ? await res.json().catch(() => null) : await res.text();
  if (!res.ok) {
    let message = "خطای نامشخص";
    const detail = data && data.detail !== undefined ? data.detail : data;
    if (typeof detail === "string") message = detail;
    else if (detail && typeof detail === "object" && detail.error) message = detail.error;
    else if (Array.isArray(detail) && detail[0] && detail[0].msg) message = detail[0].msg;
    const error = new Error(message);
    error.status = res.status;
    error.data = data;
    throw error;
  }
  return data;
}

/* ---------------------------------------------------------- fingerprint */
async function fingerprint() {
  const parts = [
    navigator.userAgent, navigator.language, navigator.languages && navigator.languages.join(","),
    screen.width + "x" + screen.height, screen.colorDepth, window.devicePixelRatio,
    Intl.DateTimeFormat().resolvedOptions().timeZone,
    navigator.hardwareConcurrency || 0, navigator.maxTouchPoints || 0,
  ];
  try {
    const canvas = document.createElement("canvas");
    canvas.width = 200; canvas.height = 40;
    const ctx = canvas.getContext("2d");
    ctx.textBaseline = "top";
    ctx.font = "14px Arial";
    ctx.fillStyle = "#f60";
    ctx.fillRect(0, 0, 200, 40);
    ctx.fillStyle = "#069";
    ctx.fillText("azadrah-فینگرپرینت", 2, 8);
    parts.push(canvas.toDataURL().slice(-120));
  } catch (err) { /* canvas blocked: the cookie still identifies the device */ }
  const raw = parts.join("|");
  if (window.crypto && crypto.subtle) {
    const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(raw));
    return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
  }
  return String(raw.length) + raw.slice(0, 40);
}

const fmtToman = (value) => Number(value || 0).toLocaleString("en-US");
const fmtBytes = (bytes) => {
  const mb = Number(bytes || 0) / 1024 / 1024;
  if (mb >= 1024) return (mb / 1024).toFixed(2) + " گیگابایت";
  return mb.toFixed(1) + " مگابایت";
};

/* ------------------------------------------------------------------ views */
function showAuth() {
  $("#view-auth").classList.remove("hidden");
  $("#tabs").classList.add("hidden");
  document.querySelectorAll(".view").forEach((v) => v.classList.add("hidden"));
  $("#logout-btn").classList.add("hidden");
}

function showApp() {
  $("#view-auth").classList.add("hidden");
  $("#tabs").classList.remove("hidden");
  $("#logout-btn").classList.remove("hidden");
  switchView("test");
}

function switchView(name) {
  document.querySelectorAll("#tabs .tab").forEach((tab) =>
    tab.classList.toggle("active", tab.dataset.view === name));
  document.querySelectorAll(".view").forEach((view) =>
    view.classList.toggle("hidden", view.id !== "view-" + name));
  if (name === "test") renderTest();
  if (name === "shop") renderShop();
  if (name === "orders") renderOrders();
  if (name === "ai") renderAi();
  if (name === "access") renderAccess();
}

function setChip(text, cls) {
  const chip = $("#status-chip");
  chip.textContent = text;
  chip.className = "chip " + (cls || "");
}

/* ------------------------------------------------------------------- boot */
async function boot() {
  S.fp = await fingerprint();
  try {
    S.boot = await api("/api/bootstrap");
  } catch (err) {
    setChip("سرویس در دسترس نیست", "warn");
    toast("ارتباط با سرور برقرار نشد");
    return;
  }
  renderBootState();
  try {
    const me = await api("/api/auth/me");
    S.user = me.user;
    showApp();
    setChip(S.user.username, "ok");
    return;
  } catch (err) { /* not logged in */ }
  try {
    const device = await api("/api/auth/device?fingerprint=" + encodeURIComponent(S.fp));
    $("#device-hint").textContent = device.hint;
    if (device.has_account) {
      document.querySelector('[data-authtab="register"]').disabled = true;
      document.querySelector('[data-authtab="login"]').click();
      $("#login-username").value = device.username || "";
    } else {
      document.querySelector('[data-authtab="register"]').click();
    }
  } catch (err) { /* offline: the forms still work */ }
  showAuth();
}

function renderBootState() {
  const boot = S.boot;
  const count = boot.inventory.available;
  if (count > 0) setChip(`${count} کانفیگ آماده`, "ok");
  else setChip("موجودی در حال آماده‌سازی", "warn");
  $("#test-quota-label").textContent = String(boot.test_quota_mb);
  const eitaa = boot.payment.eitaa_url;
  const link = $("#foot-eitaa");
  link.href = eitaa;
  link.textContent = "ایتا @" + boot.payment.eitaa_id;
}

/* -------------------------------------------------------------- test slot */
async function renderTest() {
  const body = $("#test-body");
  body.textContent = "در حال بارگذاری…";
  try {
    const data = await api("/api/test");
    body.textContent = "";
    if (!data.claimed) {
      const note = el("p", "muted",
        data.available_now ? "همین حالا می‌توانید کانفیگ تست را بگیرید."
                           : "الان کانفیگ تأییدشدهٔ آزاد نداریم؛ موتور اعتبارسنجی هر ۶۰ ثانیه موجودی را تازه می‌کند.");
      const button = el("button", "primary big", "دریافت کانفیگ رایگان ۵۰ مگابایتی");
      button.disabled = !data.available_now;
      button.onclick = claimTest;
      body.append(steps(), note, button);
      return;
    }
    const percent = Math.min(100, data.quota_bytes ? (data.used_bytes / data.quota_bytes) * 100 : 0);
    const kv = el("div", "kv");
    kv.append(
      item("حجم کل", fmtBytes(data.quota_bytes)),
      item("مصرف‌شده", fmtBytes(data.used_bytes)),
      item("باقی‌مانده", fmtBytes(data.remaining_bytes)),
      item("اعتبار", data.expires_at ? new Date(data.expires_at).toLocaleString("fa-IR") : "—"),
    );
    const bar = el("div", "bar");
    const fill = el("i");
    fill.style.width = percent.toFixed(1) + "%";
    bar.append(fill);
    const config = el("div", "config", data.config_uri || "—");
    const actions = el("div", "row");
    const copy = el("button", "primary big", "کپی کانفیگ");
    copy.onclick = () => copyText(data.config_uri, "کانفیگ کپی شد — حالا در برنامه پیست کنید");
    const save = el("button", "", "دانلود فایل کانفیگ");
    save.onclick = () => downloadConfig(data.config_uri);
    actions.append(copy, save);
    const note = el("p", "hint", data.note);
    body.append(kv, bar, config, actions, useGuide(), note);
    if (!data.measured) body.append(reportForm());
  } catch (err) {
    body.textContent = err.message;
  }
}

function item(label, value) {
  const box = el("div", "item");
  box.append(el("span", "", label), el("b", "", value));
  return box;
}

function reportForm() {
  const wrap = el("div", "row");
  const input = el("input");
  input.placeholder = "مصرف واقعی‌ات را به مگابایت بنویس";
  input.type = "number";
  input.min = "0";
  const button = el("button", "", "ثبت مصرف");
  button.onclick = async () => {
    const mb = Number(input.value || 0);
    if (!(mb > 0)) return toast("عدد مگابایت را وارد کنید");
    try {
      const res = await api("/api/test/report", { method: "POST", body: { megabytes: mb } });
      toast("ثبت شد؛ باقی‌مانده: " + fmtBytes(res.remaining_bytes));
      renderTest();
    } catch (err) { toast(err.message); }
  };
  wrap.append(input, button);
  return wrap;
}

/* ---------------------------------------------------------- plain-language */
function steps() {
  const box = el("ol", "steps");
  ["دکمهٔ پایین را بزنید؛ کانفیگ همین‌جا نمایش داده می‌شود.",
   "کانفیگ را کپی کنید (یا فایلش را دانلود کنید).",
   "برنامهٔ v2rayNG (اندروید) یا Hiddify / Streisand (آیفون) یا v2rayN (ویندوز) را باز کنید، «Import from clipboard» را بزنید و وصل شوید."]
    .forEach((text) => box.append(el("li", "", text)));
  return box;
}

function useGuide() {
  const box = el("div", "guide");
  box.append(el("b", "", "چطور وصل شوم؟"),
             el("p", "", "۱) دکمهٔ «کپی کانفیگ» را بزنید. ۲) برنامهٔ v2rayNG را باز کنید و «Import from clipboard» را بزنید. ۳) دکمهٔ اتصال را روشن کنید."),
             el("p", "", "اگر «کپی» کار نکرد، «دانلود فایل کانفیگ» را بزنید و در برنامه با گزینهٔ Import from file همان فایل را بدهید."));
  return box;
}

function downloadConfig(uri) {
  if (!uri) return toast("کانفیگی برای دانلود نیست");
  const blob = new Blob([uri + "\n"], { type: "text/plain" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "azadrah-config.txt";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 4000);
  toast("فایل ذخیره شد؛ در برنامه Import from file کنید");
}

async function claimTest() {
  try {
    const res = await api("/api/test/claim", { method: "POST" });
    toast("کانفیگ تست شما آماده شد");
    if (res.config_uri) copyText(res.config_uri, "کانفیگ کپی شد");
    renderTest();
  } catch (err) { toast(err.message); }
}

/* ------------------------------------------------------------------- shop */
async function renderShop() {
  if (!S.plans) S.plans = await api("/api/plans");
  const volumes = S.plans.volumes_gb;
  const durations = S.plans.durations_days;
  if (!S.volume) S.volume = volumes[0];
  if (!S.duration) S.duration = durations[0];

  const volumeBox = $("#volume-chips");
  volumeBox.textContent = "";
  volumes.forEach((gb) => {
    const chip = el("button", "chipbtn" + (gb === S.volume ? " active" : ""), gb + " گیگ");
    chip.onclick = () => { S.volume = gb; renderShop(); };
    volumeBox.append(chip);
  });

  const durationBox = $("#duration-chips");
  durationBox.textContent = "";
  durations.forEach((days) => {
    const chip = el("button", "chipbtn" + (days === S.duration ? " active" : ""), days + " روزه");
    chip.onclick = () => { S.duration = days; renderShop(); };
    durationBox.append(chip);
  });

  S.plan = S.plans.plans.find((p) => p.gb === S.volume && p.days === S.duration) || null;
  $("#plan-name").textContent = S.plan ? `${S.plan.gb} گیگابایت / ${S.plan.days} روز` : "—";
  $("#plan-price").textContent = S.plan ? fmtToman(S.plan.price_toman) + " تومان" : "—";
}

async function createOrder() {
  if (!S.plan) return;
  const button = $("#create-order");
  button.disabled = true;
  try {
    const res = await api("/api/orders", { method: "POST", body: { plan_code: S.plan.plan_code } });
    renderPayment(res);
    toast("سفارش ثبت شد؛ مبلغ را واریز کنید");
  } catch (err) {
    toast(err.message);
  } finally {
    button.disabled = false;
  }
}

function renderPayment(res) {
  const card = $("#payment-card");
  card.textContent = "";
  card.classList.remove("hidden");
  const pay = res.payment;
  card.append(el("h2", "", "اطلاعات پرداخت"));
  const kv = el("div", "kv");
  const cardRow = el("div", "item");
  cardRow.append(el("span", "", "شماره کارت"));
  const cardValue = el("b", "", pay.card_number);
  cardRow.append(cardValue);
  const copyBtn = el("button", "copy", "کپی شماره کارت");
  copyBtn.onclick = () => copyText(pay.card_number, "شماره کارت کپی شد");
  cardRow.append(copyBtn);
  kv.append(cardRow, item("مبلغ", fmtToman(pay.amount_toman) + " تومان"),
            item("شماره سفارش", res.order.reference));
  const eitaa = el("a", "", "@" + pay.eitaa_id);
  eitaa.href = pay.eitaa_url;
  eitaa.target = "_blank";
  eitaa.rel = "noopener";
  const eitaaRow = el("div", "item");
  eitaaRow.append(el("span", "", "ارسال فیش در ایتا"), eitaa);
  kv.append(eitaaRow);
  card.append(kv, el("p", "hint", pay.instruction));
  const go = el("button", "primary", "کد دریافتی را وارد می‌کنم");
  go.onclick = () => switchView("orders");
  card.append(go);
}

/* ----------------------------------------------------------------- orders */
async function renderOrders() {
  const body = $("#orders-body");
  body.textContent = "در حال بارگذاری…";
  try {
    const orders = await api("/api/orders");
    body.textContent = "";
    if (!orders.length) {
      body.append(el("p", "muted", "هنوز سفارشی ثبت نکرده‌اید."));
      return;
    }
    orders.forEach((order) => body.append(orderCard(order)));
  } catch (err) {
    body.textContent = err.message;
  }
}

function orderCard(order) {
  const box = el("div", "order" + (order.status === "delivered" ? " done" : ""));
  const head = el("div", "head");
  head.append(el("strong", "", `${order.gb} گیگ / ${order.days} روز`),
              el("span", "", fmtToman(order.price_toman) + " تومان"),
              el("span", "badge " + (order.status === "delivered" ? "done" : "wait"),
                 order.status === "delivered" ? "تحویل شده" : "منتظر کد"));
  box.append(head);
  box.append(el("div", "tiny", "شماره سفارش: " + order.reference));
  if (order.status === "delivered") {
    box.append(el("div", "done-banner", "✅ کانفیگ شما آماده است — همین حالا قابل استفاده"));
    const config = el("div", "config");
    config.append(el("small", "config-label", "کانفیگ (این رشته را کامل کپی کنید)"));
    const raw = el("code", "config-uri", order.config_uri || "—");
    raw.dir = "ltr";
    config.append(raw);
    const row = el("div", "row");
    const copy = el("button", "primary big", "کپی کانفیگ");
    copy.onclick = () => copyText(order.config_uri, "کانفیگ کپی شد — در برنامه پیست کنید");
    const save = el("button", "big-secondary", "دانلود فایل کانفیگ");
    save.onclick = () => downloadConfig(order.config_uri);
    row.append(copy, save);
    box.append(config, row, useGuide());
    if (order.usage && order.usage.limit_bytes) {
      const percent = Math.min(100, (order.usage.used_bytes / order.usage.limit_bytes) * 100);
      const bar = el("div", "bar");
      const fill = el("i");
      fill.style.width = percent.toFixed(1) + "%";
      bar.append(fill);
      box.append(bar, el("div", "tiny",
        `مصرف: ${fmtBytes(order.usage.used_bytes)} از ${fmtBytes(order.usage.limit_bytes)}`));
    } else {
      box.append(el("div", "tiny", "حجم این کانفیگ روی پنل بالادست سنجیده نمی‌شود."));
    }
    return box;
  }
  box.append(el("div", "code-help",
    "کد ۱۱ رقمی را از ایتا (یا فایل متنی کدها) بگیر و همین‌جا وارد کن. بعد از تأیید کد، کانفیگ در همین کارت با دکمهٔ کپی نمایش داده می‌شود."));
  const input = el("input", "code-input");
  input.placeholder = "کد ۱۱ رقمی را اینجا بزن";
  input.maxLength = 15;
  input.inputMode = "numeric";
  input.autocomplete = "off";
  const button = el("button", "primary", "تأیید کد و دریافت کانفیگ");
  button.onclick = async () => {
    button.disabled = true;
    try {
      const res = await api(`/api/orders/${order.reference}/redeem`,
        { method: "POST", body: { code: input.value } });
      toast("✅ کد پذیرفته شد؛ کانفیگ تحویل داده شد");
      copyText(res.config_uri, "کانفیگ کپی شد — در برنامه پیست کنید");
      await renderOrders();
      const fresh = document.querySelector(".order.done");
      if (fresh) fresh.scrollIntoView({ behavior: "smooth", block: "center" });
    } catch (err) {
      toast(err.message);
      button.disabled = false;
    }
  };
  box.append(input, button);
  return box;
}

/* --------------------------------------------------------------------- ai */
async function renderAi() {
  const select = $("#ai-provider");
  if (!select.dataset.loaded) {
    try {
      const data = await api("/api/ai/catalog");
      select.textContent = "";
      const auto = el("option", "", `خودکار (${data.configured_count} سرویس آماده)`);
      auto.value = "";
      select.append(auto);
      data.providers.filter((p) => p.configured).forEach((p) => {
        const option = el("option", "", p.name + " — " + p.models[0]);
        option.value = p.slug;
        select.append(option);
      });
      select.dataset.loaded = "1";
      if (!data.configured_count) {
        $("#ai-thread").append(el("div", "msg bot",
          "هنوز هیچ کلید هوش مصنوعی ثبت نشده است. مالک سایت باید از کنسول مالک، کلید یکی از ارائه‌دهنده‌ها را اضافه کند."));
      }
    } catch (err) { toast(err.message); }
  }
  const me = await api("/api/auth/me").catch(() => null);
  if (me) $("#ai-budget").textContent = `سهمیهٔ امروز: ${me.user.ai_remaining} پیام`;
}

async function sendAi(event) {
  event.preventDefault();
  const input = $("#ai-input");
  const text = input.value.trim();
  if (!text) return;
  const thread = $("#ai-thread");
  const mine = el("div", "msg user", text);
  thread.append(mine);
  thread.scrollTop = thread.scrollHeight;
  input.value = "";
  try {
    const res = await api("/api/ai/chat", { method: "POST",
      body: { message: text, provider: $("#ai-provider").value } });
    const answer = el("div", "msg bot", res.reply);
    answer.append(el("span", "meta",
      `${res.provider_name} · ${res.model} · ${res.latency_ms}ms` +
      (res.fallback_used ? " · با جایگزین" : "")));
    thread.append(answer);
    thread.scrollTop = thread.scrollHeight;
    $("#ai-budget").textContent = `سهمیهٔ امروز: ${res.ai_remaining} پیام`;
  } catch (err) {
    thread.append(el("div", "msg bot", "خطا: " + err.message));
  }
}

/* ----------------------------------------------------------------- access */
async function renderAccess() {
  const body = $("#mirrors-body");
  body.textContent = "در حال بارگذاری…";
  try {
    const data = await api("/api/mirrors");
    body.textContent = "";
    if (data.portal) {
      const pinned = el("div", "item portal");
      const link = el("a", "", "آدرس همیشگی: " + data.portal);
      link.href = data.portal;
      link.target = "_blank";
      link.rel = "noopener";
      pinned.append(link);
      const copy = el("button", "copy", "کپی");
      copy.onclick = () => copyText(data.portal, "آدرس همیشگی کپی شد");
      pinned.append(copy);
      body.append(pinned, el("p", "hint", "این آدرس همیشه ثابت است و فهرست آدرس‌های زندهٔ سایت را نشان می‌دهد."));
    }
    if (!data.mirrors.length) {
      body.append(el("p", "muted", "آدرس جایگزینی ثبت نشده است. همین آدرس و کانال ایتا را نگه دارید."));
    }
    data.mirrors.forEach((url) => {
      const row = el("div", "item");
      const link = el("a", "", url);
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener";
      row.append(link);
      const copy = el("button", "copy", "کپی");
      copy.onclick = () => copyText(url, "آدرس کپی شد");
      row.append(copy);
      body.append(row);
    });
    body.append(el("p", "hint",
      "اگر پیام Error 1033 یا «تونل قطع شد» دیدی، یعنی آدرس همان لحظه عوض شده؛ " +
      "از آدرس همیشگی بالا آدرس تازه را بردار. آدرس‌ها هر ۱۰ ثانیه چک می‌شوند و مرده‌ها فوراً حذف می‌شوند."));
    const eitaa = el("a", "", "کانال ایتا: @" + S.boot.payment.eitaa_id);
    eitaa.href = S.boot.payment.eitaa_url;
    eitaa.target = "_blank";
    eitaa.rel = "noopener";
    body.append(eitaa);
    $("#limits-note").textContent = data.limits;
  } catch (err) {
    body.textContent = err.message;
  }
}

/* ------------------------------------------------------------------- auth */
async function doLogin(event) {
  event.preventDefault();
  const error = $("#auth-error");
  error.classList.add("hidden");
  try {
    await api("/api/auth/login", { method: "POST", body: {
      username: $("#login-username").value.trim(),
      password: $("#login-password").value,
      fingerprint: S.fp,
    } });
    const me = await api("/api/auth/me");
    S.user = me.user;
    showApp();
    setChip(S.user.username, "ok");
    toast("خوش آمدید " + S.user.username);
  } catch (err) {
    error.textContent = err.message;
    error.classList.remove("hidden");
  }
}

async function doRegister(event) {
  event.preventDefault();
  const error = $("#auth-error");
  error.classList.add("hidden");
  try {
    const res = await api("/api/auth/register", { method: "POST", body: {
      username: $("#reg-username").value.trim(),
      password: $("#reg-password").value,
      fingerprint: S.fp,
    } });
    S.user = res.user;
    showApp();
    setChip(S.user.username, "ok");
    toast("حساب ساخته شد — این تنها حساب شماست");
  } catch (err) {
    error.textContent = err.message;
    error.classList.remove("hidden");
  }
}

async function doLogout() {
  await api("/api/auth/logout", { method: "POST" }).catch(() => null);
  S.user = null;
  location.reload();
}

/* ------------------------------------------------------------------- wire */
document.querySelectorAll("[data-authtab]").forEach((tab) => {
  tab.onclick = () => {
    document.querySelectorAll("[data-authtab]").forEach((t) => t.classList.toggle("active", t === tab));
    $("#login-form").classList.toggle("hidden", tab.dataset.authtab !== "login");
    $("#register-form").classList.toggle("hidden", tab.dataset.authtab !== "register");
  };
});
document.querySelectorAll("#tabs .tab").forEach((tab) => {
  tab.onclick = () => switchView(tab.dataset.view);
});
$("#login-form").onsubmit = doLogin;
$("#register-form").onsubmit = doRegister;
$("#logout-btn").onclick = doLogout;
$("#create-order").onclick = createOrder;
$("#ai-form").onsubmit = sendAi;

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => null));
}
boot();
