#!/usr/bin/env python3
"""Export the still-valid codes as plain-text files the owner can use offline.

    python deploy/export_codes.py --per-plan 200

Writes `data/codes_txt/<PLAN>.txt` (one code per line, ready to copy into Eitaa)
plus `data/codes_txt/README.txt` explaining the rules. A code is exported only
if it exists in the database, is unused, and is not already reserved for an
order — so nothing exported here can collide with a code the site handed out.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load_env() -> None:
    """Read .env like run_prod.sh does: the HMAC key there is what hashed the codes."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


load_env()

from sqlalchemy import select                                    # noqa: E402

from app.config import settings                                   # noqa: E402
from app.db import SessionLocal, init_db                          # noqa: E402
from app.models import Code                                       # noqa: E402
from app.security import code_hash                                # noqa: E402
from app.services import codes as code_service                    # noqa: E402
from app.services import pricing                                  # noqa: E402

OUT = Path(settings.data_dir) / "codes_txt"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-plan", type=int, default=settings.codes_per_plan)
    args = parser.parse_args()
    init_db()
    OUT.mkdir(parents=True, exist_ok=True)
    db = SessionLocal()
    total = 0
    rows: list[tuple[str, list[str]]] = []
    try:
        for plan in pricing.catalogue():
            code = plan["plan_code"]
            available: list[str] = []
            for plain in code_service._csv_codes(code):
                row = db.scalar(select(Code).where(Code.code_hash == code_hash(plain)))
                if row is None or row.used_at is not None or row.reserved_for_order_id is not None:
                    continue
                available.append(plain)
                if len(available) >= args.per_plan:
                    break
            rows.append((code, available))
            total += len(available)
    finally:
        db.close()

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    combined: list[str] = []
    for plan in pricing.catalogue():
        code = plan["plan_code"]
        available = dict(rows)[code]
        title = f"{plan['gb']} گیگ / {plan['days']} روز"
        price = f"{plan['price_toman']:,}".replace(",", "٬")
        header = (f"# آزادراه — پلن {title} (کد پلن: {code})\n"
                  f"# قیمت: {price} تومان · تعداد کد: {len(available)} · تاریخ ساخت فایل: {stamp}\n"
                  f"# هر کد فقط یک‌بار و فقط برای سفارش همین پلن کار می‌کند.\n")
        (OUT / f"{code}.txt").write_text(header + "\n".join(available) + "\n", encoding="utf-8")
        combined.append(header + "\n".join(available) + "\n")

    (OUT / "همه-کدها.txt").write_text(
        "# آزادراه — همهٔ کدها، تفکیک‌شده بر اساس پلن\n"
        f"# تاریخ: {stamp} · تعداد پلن: {len(rows)} · مجموع کد: {total}\n\n"
        + "\n".join(combined), encoding="utf-8")
    (OUT / "README.txt").write_text(
        "آزادراه — فایل‌های کد آفلاین\n"
        "=========================\n\n"
        "۱) هر پلن یک فایل دارد: <کد پلن>.txt  (مثال: G2D1.txt = ۲ گیگ / ۱ روز)\n"
        "۲) کد ۱۱ رقمی را از فایل همان پلن بردار و در ایتا برای خریدار بفرست.\n"
        "۳) خریدار کد را در سایت، در کارت سفارش خودش، وارد می‌کند و کانفیگ را می‌گیرد.\n"
        "۴) هر کد یک‌بارمصرف است و فقط برای سفارشِ همان پلن پذیرفته می‌شود.\n"
        f"۵) اعتبار هر کد تا {settings.code_ttl_days} روز از زمان ساخت است.\n\n"
        "نکته: این فایل‌ها از سرور خوانده شده‌اند؛ اگر کدی را قبلاً فروخته‌اید، دوباره نفروشید.\n"
        "برای ساخت کدهای تازه:  python deploy/export_codes.py --per-plan 200\n",
        encoding="utf-8")
    print(f"exported {total} codes for {len(rows)} plans -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
