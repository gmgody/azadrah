"""11-digit single-use codes.

Layout:  BBBBB SSSSS C
         batch  serial  check-digit (Luhn over the ten digits)

Why this shape:
* 5+5 gives 10^10 combinations per batch and 300 codes per plan per batch, so a
  plan can be restocked 33 million times before collision matters;
* the Luhn digit rejects typos and ~90% of random guesses before they touch the
  database;
* only an HMAC of the digits is stored, so a database leak cannot be redeemed;
* a code is bound to one plan and must be used against an open order of that
  plan, which makes a forwarded screenshot useless on its own;
* single use is enforced by an atomic UPDATE ... WHERE used_at IS NULL.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from ..config import settings
from ..models import Code
from ..security import code_hash

PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# ---------------------------------------------------------------- new format
# 26 characters, letters and digits: 25 random symbols + 1 check symbol.
# I, L and O are left out so nothing can be misread; the normaliser maps the
# look-alikes back (O->0, I/L->1), so a buyer typing from a screenshot still wins.
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTUVWXYZ"     # 33 symbols
CODE26_LEN = 26


def normalize(code: str) -> str:
    """Accept Persian digits, spaces and dashes; return the bare 11 digits."""
    return "".join(ch for ch in (code or "").translate(PERSIAN_DIGITS) if ch.isdigit())


def luhn_digit(digits: str) -> int:
    total = 0
    for index, ch in enumerate(reversed(digits)):
        value = int(ch)
        if index % 2 == 0:                 # positions shift because the check digit comes last
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return (10 - total % 10) % 10


def is_valid(code: str) -> bool:
    digits = normalize(code)
    if len(digits) != 11:
        return False
    return luhn_digit(digits[:10]) == int(digits[10])


def normalize26(raw: str) -> str:
    """Upper-case, drop separators, repair the look-alike letters."""
    text = "".join(ch for ch in (raw or "").upper().translate(PERSIAN_DIGITS)
                   if ch.isalnum())
    return text.translate(str.maketrans({"O": "0", "I": "1", "L": "1"}))


def check26(body: str) -> str:
    total = sum((index + 1) * ALPHABET.index(ch) for index, ch in enumerate(body))
    return ALPHABET[total % len(ALPHABET)]


def build26() -> str:
    """A fresh 26-character code (25 random symbols + check symbol)."""
    import secrets
    body = "".join(secrets.choice(ALPHABET) for _ in range(CODE26_LEN - 1))
    return body + check26(body)


def is_valid26(raw: str) -> bool:
    code = normalize26(raw)
    if len(code) != CODE26_LEN or any(ch not in ALPHABET for ch in code):
        return False
    return check26(code[:-1]) == code[-1]


def build(batch: str, serial: int) -> str:
    body = f"{batch}{serial:05d}"
    return body + str(luhn_digit(body))


def next_batch_number(db) -> str:
    """Batch numbers are global: the same 11-digit string is never issued twice,
    not even for two different plans (codes are unique across the whole service)."""
    rows = db.scalars(select(Code.batch)).all()
    numbers = [int(b) for b in rows if str(b).isdigit()]
    return f"{(max(numbers) if numbers else 0) + 1:05d}"


def generate_batch(db, plan_code: str, count: int | None = None,
                   batch: str | None = None) -> list[str]:
    """Create `count` codes for a plan. Returns the plaintext codes exactly once."""
    count = count or settings.codes_per_plan
    batch = batch or next_batch_number(db)
    if not batch.isdigit() or len(batch) != 5:
        raise ValueError("batch must be exactly 5 digits")
    expires = datetime.now(timezone.utc) + timedelta(days=settings.code_ttl_days)
    existing = db.scalar(select(Code.seq).where(Code.plan_code == plan_code,
                                                Code.batch == batch).order_by(Code.seq.desc()))
    start = (existing or 0) + 1
    plain: list[str] = []
    rows: list[Code] = []
    for offset in range(count):
        serial = start + offset
        if serial > 99999:
            raise ValueError("batch exhausted")
        code = build(batch, serial)
        plain.append(code)
        rows.append(Code(code_hash=code_hash(code), plan_code=plan_code, batch=batch,
                         seq=serial, check_digit=int(code[-1]), expires_at=expires))
    db.add_all(rows)
    db.flush()
    return plain


def write_csv(plan_code: str, codes: list[str], directory=None) -> str:
    directory = directory or (settings.data_dir / "codes")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{plan_code}.csv"
    is_new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        if is_new:
            writer.writerow(["plan_code", "code", "generated_at"])
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for code in codes:
            writer.writerow([plan_code, code, stamp])
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return str(path)


class CodeError(Exception):
    """Redemption failure with a Persian, user-facing reason."""


def check(db, raw: str, plan_code: str) -> Code:
    """Validate a code for a plan without consuming it."""
    digits = normalize(raw)
    if len(digits) != 11:
        raise CodeError("کد باید ۱۱ رقم باشد.")
    if not is_valid(digits):
        raise CodeError("کد معتبر نیست (رقم کنترلی نمی‌خورد).")
    row = db.scalar(select(Code).where(Code.code_hash == code_hash(digits)))
    if row is None:
        raise CodeError("این کد در سیستم نیست.")
    if row.used_at is not None:
        raise CodeError("این کد قبلاً استفاده شده است.")
    if row.expires_at and row.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise CodeError("این کد منقضی شده است.")
    if row.plan_code != plan_code:
        raise CodeError("این کد برای پلن انتخابی شما صادر نشده است.")
    return row


def consume(db, code: Code, user_id: int, order_id: int) -> None:
    """Atomically mark a code used; raises CodeError if someone raced us."""
    result = db.execute(update(Code).where(Code.id == code.id, Code.used_at.is_(None))
                        .values(used_at=datetime.now(timezone.utc),
                                used_by_user_id=user_id, used_by_order_id=order_id))
    if result.rowcount != 1:
        raise CodeError("این کد همین لحظه توسط دیگری استفاده شد.")


# --------------------------------------------------------- owner issuance ---
def restock(db, plan_code: str, count: int | None = None) -> list[str]:
    """Generate a fresh batch for one plan and append it to its CSV."""
    plain = generate_batch(db, plan_code, count=count or settings.codes_per_plan)
    write_csv(plan_code, plain)
    return plain


def _csv_codes(plan_code: str) -> list[str]:
    path = settings.data_dir / "codes" / f"{plan_code}.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return [row["code"] for row in csv.DictReader(handle) if row.get("code")]


def plaintext_for(db, code_row: Code) -> str | None:
    """Find the plaintext of a stored code by matching its HMAC against the CSV."""
    for candidate in _csv_codes(code_row.plan_code):
        if code_hash(candidate) == code_row.code_hash:
            return candidate
    return None


def reserve_for_order(db, order) -> dict:
    """Give this order one unused code of its plan (idempotent).

    The plaintext lives only in ``data/codes/<plan>.csv``; the database keeps the
    HMAC. A second call returns the same code instead of burning another one.
    """
    existing = db.scalar(select(Code).where(Code.reserved_for_order_id == order.id,
                                            Code.used_at.is_(None)))
    if existing is not None:
        plain = plaintext_for(db, existing)
        if plain:
            return {"code": plain, "plan_code": existing.plan_code, "reused": True}

    for _ in range(2):                     # second pass runs after a restock
        row = db.scalar(select(Code).where(Code.plan_code == order.plan_code,
                                           Code.used_at.is_(None),
                                           Code.reserved_for_order_id.is_(None),
                                           Code.expires_at > datetime.now(timezone.utc))
                        .order_by(Code.id))
        if row is not None:
            plain = plaintext_for(db, row)
            if plain is None:              # CSV lost: retire this row and try the next
                row.expires_at = datetime.now(timezone.utc)
                db.flush()
                continue
            row.reserved_for_order_id = order.id
            row.reserved_at = datetime.now(timezone.utc)
            db.commit()
            return {"code": plain, "plan_code": row.plan_code, "reused": False}
        restock(db, order.plan_code)
        db.commit()
    raise CodeError("کد آزادی برای این پلن نمانده است؛ ابتدا کد بسازید.")


def reservation_for_order(db, order_id: int) -> Code | None:
    return db.scalar(select(Code).where(Code.reserved_for_order_id == order_id))
