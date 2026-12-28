#!/usr/bin/env python3
"""Build the offline shop file — the only thing that works on a national intranet.

When international traffic is cut, no foreign host (deed.page, telegra.ph, the
tunnels) can be reached at all. What still works is Eitaa: so the shop is packed
into ONE self-contained HTML file the owner can send as a file in Eitaa. It needs
no internet, no CDN and no server — plans, prices, the card, the steps, and (if a
config is given) the delivered config with import instructions.

    python deploy/offline_pack.py                       # blank shop card
    python deploy/offline_pack.py --order AZ2FQQ5N --config "vmess://..." --code 00001000025
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app.services.site_page import render  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(os.getenv("AZD_DATA_DIR", ROOT / "data")) / "offline"
CARD = os.getenv("AZD_CARD_NUMBER", "6037991928521081")
EITAA = os.getenv("AZD_EITAA_ID", "Tp11zz")
LOCAL_API = os.getenv("AZD_LOCAL_API", "http://127.0.0.1:8010")


def plans() -> list[dict]:
    try:
        with urllib.request.urlopen(f"{LOCAL_API}/api/plans", timeout=10) as response:
            data = json.loads(response.read())
        return data.get("plans", data) if isinstance(data, dict) else data
    except Exception:                                   # noqa: BLE001
        return []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--order", default="")
    parser.add_argument("--config", default="")
    parser.add_argument("--code", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    page = render([], plans(), card=CARD, eitaa=EITAA, offline=True,
                  config_uri=args.config, order_ref=args.order, code=args.code)
    OUT.mkdir(parents=True, exist_ok=True)
    name = f"azadrah-{args.order}.html" if args.order else "azadrah-shop-offline.html"
    target = pathlib.Path(args.out) if args.out else OUT / name
    target.write_text(page, encoding="utf-8")
    print(f"offline pack: {target} ({target.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
