# آوردن آزادراه روی Hugging Face (آدرس همیشگی، رایگان، بدون کارت)

الان سایت روی دو تونل موازی زنده است و صفحهٔ همیشگی **https://azadrah.deed.page** فهرست
آدرس‌های زنده را نشان می‌دهد. برای اینکه خودِ سایت هم یک آدرس ثابت و همیشگی داشته باشد،
دو کار لازم است که فقط با حساب خودتان انجام می‌شود (من نمی‌توانم حساب بسازم).

## کاری که از سمت من آماده و تست شده است

- `Dockerfile` پورت را از `$PORT` می‌خواند و روی `7860` (پورت Hugging Face) هم اجرا می‌شود؛
  healthcheck هم با همان پورت کار می‌کند.
- مسیر Postgres (برای Neon) واقعی است: درایور `psycopg2-binary` به `requirements.txt` اضافه شد،
  `ensure_schema` نوع ستون‌ها را با dialect خودِ دیتابیس می‌سازد (قبلاً `DATETIME` می‌ساخت که در
  Postgres خطا می‌دهد) و یک تست (`tests/test_postgres_compat.py`) همهٔ جدول‌ها و DDL مهاجرت را
  با dialect پستگرس کامپایل می‌کند.
- `deploy/huggingface/README.md` با متادیتای لازم (`sdk: docker`، `app_port: 7860`).
- `deploy/deploy_hf.sh`: یک دستور برای فرستادن کل پروژه به Space.

## چهار قدم برای شما (حدود ۵ دقیقه)

1. **Space بساز:** https://huggingface.co/new-space → نام دلخواه → **Docker** → **Blank** → Create.
2. **توکن بنویس:** https://huggingface.co/settings/tokens → New token → نوع **Write** → کپی.
3. **دیتابیس (توصیه‌شده):** https://neon.tech → حساب رایگان → Create project →
   connection string را کپی کن (چیزی شبیه `postgresql://user:pass@ep-xxx.neon.tech/neondb`).
   اگر این را نسازی، Space باز هم کار می‌کند ولی با هر rebuild کاربران و کدها صفر می‌شوند.
4. **به من بده:** `HF_TOKEN` و `HF_SPACE` (به شکل `username/space-name`) و اگر ساختی
   `DATABASE_URL`. من همان لحظه دیپلوی می‌کنم و آدرس نهایی + کلید مالک را تحویل می‌دهم.

   یا اگر خودت راحت‌تری، همین را در ترمینال بزن:

   ```bash
   HF_TOKEN=hf_xxx HF_SPACE=<username>/<space-name> bash deploy/deploy_hf.sh
   ```

بعد از آپلود، در Space → **Settings → Variables and secrets** این‌ها را بگذار:

| نام | مقدار |
|---|---|
| `AZD_OWNER_KEY` | یک رشتهٔ تصادفی قوی (کلید پنل مالک) |
| `AZD_SECRET_KEY` | ۶۴ کاراکتر تصادفی |
| `DATABASE_URL` | رشتهٔ Neon (اختیاری ولی توصیه‌شده) |
| `AZD_ENV` | `production` |

آدرس نهایی: `https://<username>-<space-name>.hf.space`

## چه چیزی عوض می‌شود، چه چیزی نه

- **بهتر:** آدرس ثابت، بدون تونل، بدون ری‌استارت شدن آدرس، SSL رایگان.
- **همان‌طور می‌ماند:** همهٔ قابلیت‌های سایت (۲۸ پلن، کد ۱۱ رقمی، موتور ۶۰ ثانیه‌ای، ۲۵ سرویس AI).
- **محدودیت تازه:** Space رایگان بعد از ۴۸ ساعت بی‌کاری می‌خوابد و با اولین بازدید بیدار
  می‌شود (چند ثانیه). اگر «همیشه بیدار» می‌خواهی، گزینه‌اش VPS/Fly با کارت بانکی است
  (`deploy/HOSTING.md`).
- مهم نیست کدام مسیر را انتخاب کنی؛ صفحهٔ `azadrah.deed.page` همیشه بماند و آدرس‌ها را
  به‌روز نگه می‌دارد.
