#!/usr/bin/env python3
"""Make the owner's 26-character code sheets (letters + digits).

    python deploy/make_codes26.py --per-plan 200

Writes `data/codes_txt26/<PLAN>.txt` (one code per line, ready to paste into
Eitaa) plus a combined `data/codes_txt26/همه-کدها.txt`. Running it again only
tops up a plan to `--per-plan`, so codes already handed to a buyer never change.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services import codes as code_service      # noqa: E402
from app.services import pricing                    # noqa: E402

OUT = ROOT / "data" / "codes_txt26"

HEADER = ("# کدهای ۲۶ کاراکتری آزادراه — هر کد یک‌بارمصرف است.\n"
          "# هر خط = یک کد؛ می‌توانی مستقیم در ایتا برای مشتری بفرستی.\n")


def read_existing(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-plan", type=int, default=200)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    seen: set[str] = set()
    for path in OUT.glob("*.txt"):
        seen.update(read_existing(path))

    total_new = 0
    combined: list[str] = []
    for plan in pricing.catalogue():
        name = plan["plan_code"]
        path = OUT / f"{name}.txt"
        current = read_existing(path)
        while len(current) < args.per_plan:
            code = code_service.build26()
            if code in seen:
                continue
            seen.add(code)
            current.append(code)
            total_new += 1
        path.write_text(HEADER + "\n".join(current) + "\n", encoding="utf-8")
        combined.append(f"# {name}\n" + "\n".join(current))
        print(f"{name}: {len(current)} codes ({path})")

    (OUT / "همه-کدها.txt").write_text(HEADER + "\n\n".join(combined) + "\n", encoding="utf-8")
    print(f"new codes: {total_new} · total: {len(seen)} · {OUT/'همه-کدها.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
