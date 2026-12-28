"use strict";
const $ = (s) => document.querySelector(s);
const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x !== undefined) n.textContent = x; return n; };
const num = (v) => Number(v || 0).toLocaleString("en-US");
let KEY = localStorage.getItem("azd_owner_key") || "";

function toast(msg) {
  const box = $("#toast");
  box.textContent = msg;
  box.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => box.classList.remove("show"), 2400);
}

async function api(path, options = {}) {
  const opts = { headers: { "X-Owner-Key": KEY }, ...options };
  if (opts.body && typeof opts.body !== "string") {
    opts.headers["content-type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, opts);
  if (!res.ok) {
    let message = "HTTP " + res.status;
    try { const data = await res.json(); message = data.detail || message; } catch (e) {}
    throw new Error(typeof message === "string" ? message : "خطا");
  }
  const type = res.headers.get("content-type") || "";
  return type.includes("json") ? res.json() : res.text();
}

async function loadStats() {
  try {
    const s = await api("/api/owner/stats");
    const box = $("#stats");
    box.textContent = "";
    [["کاربران", num(s.users)], ["سفارش‌ها", num(s.orders)],
     ["منتظر کد", num(s.awaiting_payment)], ["تحویل‌شده", num(s.delivered)],
     ["کد کل / مصرف‌شده", num(s.codes_total) + " / " + num(s.codes_used)],
     ["کانفیگ تأییدشده", num(s.inventory.approved)],
     ["قابل تحویل", num(s.inventory.available)],
     ["آخرین چرخه", s.engine.last_cycle_at || "—"]]
      .forEach(([k, v]) => {
        const row = el("div", "item");
        row.append(el("span", "", k), el("b", "", v));
        box.append(row);
      });
    $("#owner-status").textContent = "کلید پذیرفته شد · سرویس‌های AI آماده: " + (s.configured_ai.join(", ") || "هیچ");
    $("#owner-status").classList.remove("hidden");
  } catch (err) { toast(err.message); }
}

async function loadSources() {
  try {
    const rows = await api("/api/owner/sources");
    const box = $("#sources");
    box.textContent = "";
    if (!rows.length) box.append(el("p", "muted", "منبعی ثبت نشده است."));
    rows.forEach((s) => {
      const row = el("div", "item");
      row.append(el("span", "", `${s.name} · ${s.kind} · ${s.configs} کانفیگ`));
      const badge = el("b", "", s.authorized ? "مجاز" : "غیرمجاز");
      row.append(badge);
      const del = el("button", "copy", "حذف");
      del.onclick = async () => {
        if (!confirm("حذف منبع؟")) return;
        await api(`/api/owner/sources/${s.id}`, { method: "DELETE" }).catch((e) => toast(e.message));
        loadSources(); loadStats();
      };
      row.append(del);
      if (s.last_error) row.append(el("span", "tiny", s.last_error));
      box.append(row);
    });
  } catch (err) { /* key not set yet */ }
}

async function loadCodeLinks() {
  try {
    const plans = await api("/api/plans");
    const box = $("#code-links");
    box.textContent = "";
    plans.plans.forEach((p) => {
      const row = el("div", "item");
      row.append(el("span", "", `${p.plan_code} · ${num(p.price_toman)} تومان`));
      const link = el("a", "copy", "دانلود CSV");
      link.href = `/api/owner/codes/${p.plan_code}.csv`;
      link.onclick = (event) => {
        event.preventDefault();
        fetch(link.href, { headers: { "X-Owner-Key": KEY } })
          .then((r) => r.text())
          .then((text) => {
            const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
            const a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = p.plan_code + ".csv";
            a.click();
            URL.revokeObjectURL(a.href);
          })
          .catch(() => toast("دانلود ناموفق"));
      };
      row.append(link);
      const txt = el("a", "copy", "TXT آفلاین");
      txt.href = `/api/owner/codes/txt/${p.plan_code}.txt`;
      txt.onclick = (event) => {
        event.preventDefault();
        fetch(txt.href, { headers: { "X-Owner-Key": KEY } })
          .then((r) => (r.ok ? r.text() : Promise.reject(new Error("missing"))))
          .then((text) => {
            const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
            const a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = p.plan_code + ".txt";
            a.click();
            URL.revokeObjectURL(a.href);
          })
          .catch(() => toast("فایل متنی این پلن ساخته نشده؛ export_codes را اجرا کنید"));
      };
      row.append(txt);
      box.append(row);
    });
    const all = el("div", "item");
    const allLink = el("a", "copy", "دانلود همهٔ کدها (TXT)");
    allLink.href = "/api/owner/codes/all.txt";
    allLink.onclick = (event) => {
      event.preventDefault();
      fetch(allLink.href, { headers: { "X-Owner-Key": KEY } })
        .then((r) => r.text())
        .then((text) => {
          const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = "azadrah-codes.txt";
          a.click();
          URL.revokeObjectURL(a.href);
        })
        .catch(() => toast("دانلود ناموفق"));
    };
    all.append(el("span", "", "همهٔ پلن‌ها"), allLink);
    box.prepend(all);
  } catch (err) { /* ignore until key */ }
}

async function loadOrders() {
  try {
    const rows = await api("/api/owner/orders?state=awaiting_payment");
    const box = $("#orders");
    box.textContent = "";
    if (!rows.length) box.append(el("p", "muted", "سفارش منتظر کدی نیست."));
    rows.forEach((o) => {
      const row = el("div", "item");
      row.append(el("span", "", `${o.reference} · ${o.plan_code} · کاربر ${o.user_id}`),
                 el("b", "", num(o.price_toman)));
      const issue = el("button", "small", o.code_issued ? "نمایش کد" : "صدور کد ۱۱ رقمی");
      issue.type = "button";
      const out = el("code", "code-out", "");
      issue.addEventListener("click", async () => {
        issue.disabled = true;
        try {
          const data = await api(`/api/owner/orders/${o.reference}/code`, { method: "POST" });
          out.textContent = data.code;
          out.title = "برای ارسال در ایتا انتخاب کنید";
          issue.textContent = "نمایش کد";
          issue.disabled = false;
        } catch (err) {
          issue.disabled = false;
          toast(err.message, "bad");
        }
      });
      const pack = el("a", "copy", "فایل آفلاین ایتا");
      pack.href = `/api/owner/orders/${o.reference}/offline.html`;
      pack.onclick = (event) => {
        event.preventDefault();
        fetch(pack.href, { headers: { "X-Owner-Key": KEY } })
          .then((r) => (r.ok ? r.text() : Promise.reject(new Error("failed"))))
          .then((text) => {
            const blob = new Blob([text], { type: "text/html;charset=utf-8" });
            const a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = `azadrah-${o.reference}.html`;
            a.click();
            URL.revokeObjectURL(a.href);
            toast("فایل آفلاین ساخته شد — در ایتا برای خریدار بفرست");
          })
          .catch(() => toast("ساخت فایل آفلاین ناموفق", "bad"));
      };
      row.append(issue, pack, out);
      box.append(row);
    });
  } catch (err) { /* ignore */ }
}

async function loadAiProviders() {
  try {
    const data = await fetch("/api/ai/catalog").then((r) => r.json());
    const select = $("#ai-slug");
    select.textContent = "";
    data.providers.forEach((p) => {
      const option = el("option", "", p.name + (p.free_tier ? " (سهمیهٔ رایگان)" : ""));
      option.value = p.slug;
      select.append(option);
    });
  } catch (err) { /* ignore */ }
}

$("#save-key").onclick = () => {
  KEY = $("#owner-key").value.trim();
  localStorage.setItem("azd_owner_key", KEY);
  loadAll();
};

$("#run-cycle").onclick = async () => {
  try {
    const res = await api("/api/owner/run", { method: "POST" });
    toast("چرخه اجرا شد: " + JSON.stringify(res).slice(0, 80));
    loadStats(); loadSources();
  } catch (err) { toast(err.message); }
};

$("#add-source").onclick = async () => {
  try {
    await api("/api/owner/sources", { method: "POST", body: {
      name: $("#src-name").value.trim(), kind: $("#src-kind").value,
      url: $("#src-url").value.trim(), token: $("#src-token").value,
    } });
    toast("منبع اضافه شد");
    loadSources(); loadStats();
  } catch (err) { toast(err.message); }
};

$("#gen-codes").onclick = async () => {
  try {
    const res = await api("/api/owner/codes/generate", { method: "POST", body: { plan_code: "all", count: 300 } });
    toast("انجام شد: " + JSON.stringify(res.detail).slice(0, 90));
    loadStats(); loadCodeLinks();
  } catch (err) { toast(err.message); }
};

$("#save-ai").onclick = async () => {
  try {
    const res = await api("/api/owner/ai-key", { method: "POST",
      body: { slug: $("#ai-slug").value, key: $("#ai-key").value.trim() } });
    $("#ai-state").textContent = "فعال: " + (res.configured.join(", ") || "—");
    $("#ai-state").classList.remove("hidden");
    toast("کلید ثبت شد");
  } catch (err) { toast(err.message); }
};

function loadAll() {
  if (!KEY) return;
  loadStats(); loadSources(); loadCodeLinks(); loadOrders(); loadAiProviders();
}

if (KEY) { $("#owner-key").value = KEY; loadAll(); } else { loadAiProviders(); }
