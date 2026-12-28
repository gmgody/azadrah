---
title: Azadrah
emoji: 🛣️
colorFrom: indigo
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

# آزادراه روی Hugging Face Spaces

این فایل را به‌عنوان `README.md` ریشهٔ Space استفاده کنید و بقیهٔ مخزن پروژه را کنارش بگذارید.

1. Space از نوع **Docker / Blank** بسازید.
2. کل مخزن (همین `Dockerfile`) را آپلود کنید.
3. در **Settings → Variables and secrets**:
   - `AZD_OWNER_KEY` = کلید مالک (رشتهٔ تصادفی قوی)
   - `AZD_SECRET_KEY` = یک رشتهٔ ۶۴ کاراکتری
   - `DATABASE_URL` = رشتهٔ Neon/Supabase (برای ماندگاری کاربران، سفارش‌ها و کدها)
   - `AZD_ENV` = `production`
4. Space خودش پورت `app_port: 7860` را باز می‌کند؛ `PORT` را دستی ست نکنید.

آدرس دائمی: `https://<user>-<space>.hf.space`

نکته: بدون `DATABASE_URL`، دیتابیس SQLite روی دیسک موقت Space است و با هر rebuild صفر
می‌شود. چرخهٔ موتور هر ۶۰ ثانیه است و وقتی Space خواب باشد (بعد از ۴۸ ساعت بی‌کاری) تا
اولین بازدید بیدار نمی‌شود.
