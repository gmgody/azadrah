"""Price list: anchored at 2 GB / 1 day = 500,000 toman, then scaled.

price(gb, days) = base * (gb / base_gb) ** vol_exp * days ** time_exp
rounded to `price_round` toman. The exponents keep 100 GB/30 d sane relative to
the anchor (a purely linear formula would make the top plan absurd).
"""
from __future__ import annotations

from ..config import settings


def plan_code(gb: int, days: int) -> str:
    return f"G{gb}D{days}"


def parse_plan(code: str) -> tuple[int, int] | None:
    code = code.strip().upper()
    if not code.startswith("G") or "D" not in code:
        return None
    gb_part, _, day_part = code[1:].partition("D")
    try:
        return int(gb_part), int(day_part)
    except ValueError:
        return None


def price_for(gb: int, days: int) -> int:
    if gb <= 0 or days <= 0:
        raise ValueError("gb and days must be positive")
    raw = (settings.price_base_toman
           * (gb / settings.price_base_gb) ** settings.volume_exponent
           * days ** settings.time_exponent)
    step = max(1, settings.round_to)
    return int(round(raw / step) * step)


def volume_per_day(price: int, gb: int, days: int) -> int:
    return int(round(price / max(1, gb * days)))


def catalogue() -> list[dict]:
    plans = []
    for gb in settings.volumes_gb:
        for days in settings.durations_days:
            price = price_for(gb, days)
            plans.append({
                "plan_code": plan_code(gb, days),
                "gb": gb,
                "days": days,
                "price_toman": price,
                "per_gb_toman": int(round(price / gb)),
                "per_day_toman": int(round(price / days)),
                "quota_bytes": gb * 1024 ** 3,
            })
    plans.sort(key=lambda p: (p["price_toman"], p["gb"]))
    return plans


def plan_or_none(code: str) -> dict | None:
    parsed = parse_plan(code)
    if parsed is None:
        return None
    gb, days = parsed
    if gb not in settings.volumes_gb or days not in settings.durations_days:
        return None
    price = price_for(gb, days)
    return {"plan_code": plan_code(gb, days), "gb": gb, "days": days,
            "price_toman": price, "quota_bytes": gb * 1024 ** 3}
