#!/usr/bin/env python3
"""Find and verify places that publish configs — beyond a single GitHub repo.

The catalogue it produces is honest: a source is only written to
`data/sources_catalog.json` after a live fetch that actually contained parsable
config URIs. Sources that fail are recorded too, with the reason, so nothing is
ever advertised that was not verified.

    python deploy/discover_sources.py            # crawl, verify, write catalogue
    python deploy/discover_sources.py --seed     # also push new findings into the DB

Discovery works from three kinds of seeds:
  * telegram  – https://t.me/s/<channel> public preview pages (plain HTML)
  * web       – pages that publish subscription links
  * github    – raw files in public repositories
New telegram channels are found by following channel links inside pages that
already worked, so the crawl grows from real, working sources only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


load_env()

import httpx                                                     # noqa: E402

from app.services.inventory import extract_uris, parse_line       # noqa: E402

DATA = Path(os.getenv("AZD_DATA_DIR", ROOT / "data"))
CATALOG = DATA / "sources_catalog.json"
UA = {"user-agent": "Mozilla/5.0 (X11; Linux x86_64) AzadrahSourceDiscovery/1.0"}

TELEGRAM_SEEDS = """
v2ray_configs_pool ProxyMTProto DirectProxy proxy_mtproto ConfigV2ray
v2rayng_configs v2ray_configs freeconfigs_iran v2rayconfigfree
ProxyDaemi proxyfinder ConfigsHUB configs_free FreeV2rayConfig
v2ray_iran proxy_v2ray_free v2rayfreeconfigs ShadowSocksConfig
V2rayConfigFree configs_v2ray ProxyConfigsFree v2ray_vless_configs
VlessConfig v2ray_configs_free proxy_mtproto_free MTProxyConfig
v2rayConfigChannel config_iran v2ray_iran_configs proxy_iran_free
ShadowSocksVpn VPNConfigFree v2ray_daily_config config_daily
NezamConfig v2ray_pool V2rayConfigsPool config_pool_free
proxy_pool_free v2ray_vip_configs TheConfigProxy proxy_mtproto_new
dailyshadowsocks ProxyKharej configkharej v2ray_kharej
mtproxy_free mtprotoproxy_configs MTProxyChannel v2rayhub
ConfigFreeIR vpn_configs_free v2ray_config_new proxynew daily_config
ConfigV2rayFree v2ray_node_free node_free_v2ray v2ray_node_daily
""".split()

WEB_SEEDS = [
    "https://raw.githubusercontent.com/ALIILAPRO/v2rayNG-Config/main/server.txt",
    "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/v2ray.txt",
    "https://raw.githubusercontent.com/mahdibland/ShadowsocksAggregator/master/Eternity.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/All_Configs_Sub.txt",
    "https://raw.githubusercontent.com/freefq/free/master/v2",
    "https://raw.githubusercontent.com/mfuu/v2ray/master/v2ray",
    "https://raw.githubusercontent.com/ts-sf/fly/main/v2",
    "https://raw.githubusercontent.com/aiboboxx/v2rayfree/main/v2",
    "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub",
    "https://raw.githubusercontent.com/mheidari98/.proxy/main/all",
    "https://raw.githubusercontent.com/Epodonios/v2ray-configs/main/All_Configs_Sub.txt",
    "https://raw.githubusercontent.com/AzadNetCH/Clash/main/AzadNet.txt",
    "https://raw.githubusercontent.com/lagzian/SS-Collector/main/splitted/mixed.txt",
    "https://raw.githubusercontent.com/soroushmirzaei/telegram-configs-collector/main/splitted/mixed",
    "https://raw.githubusercontent.com/yebekhe/TelegramV2rayCollector/main/sub/mix",
    "https://raw.githubusercontent.com/MhdiTaheri/V2rayCollector/main/sub/mix",
    "https://raw.githubusercontent.com/Surfboardv2ray/Proxy-sorter/main/local/master/final.txt",
    "https://raw.githubusercontent.com/Vauth/node/main/Main",
    "https://raw.githubusercontent.com/v2ray-links/v2ray-links/main/v2ray.txt",
    "https://raw.githubusercontent.com/roosterkid/openproxylist/main/V2RAY_RAW.txt",
    "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/vless/data.txt",
    "https://raw.githubusercontent.com/hkfires/v2ray-configs/main/configs/v2ray.txt",
    "https://raw.githubusercontent.com/mksshare/mksshare.github.io/main/README.md",
    "https://raw.githubusercontent.com/ripaojiedian/freenode/main/sub",
    "https://raw.githubusercontent.com/peasoft/NoMoreWalls/master/list.txt",
    "https://raw.githubusercontent.com/anaer/Sub/main/clash.yaml",
    "https://raw.githubusercontent.com/mahdibland/V2RayAggregator/master/Eternity",
    "https://raw.githubusercontent.com/EbraSha/ProxyCollector/main/README.md",
    "https://raw.githubusercontent.com/Firmoon/Firmoon-Config/main/sub.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mci/sub.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mtn/sub.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/irancell/sub.txt",
    "https://raw.githubusercontent.com/valdisnew/Proxy-list/main/proxy_list.txt",
    "https://raw.githubusercontent.com/roosterkid/openproxylist/main/HTTPS_RAW.txt",
    "https://raw.githubusercontent.com/MatinGhanbari/v2ray-configs/main/subscriptions/v2ray/super-sub.txt",
    "https://raw.githubusercontent.com/Kwinshadow/TelegramV2rayCollector/main/sublinks/mix.txt",
    "https://raw.githubusercontent.com/Seyed-Alireza-Hosseini/v2ray/main/sub.txt",
    "https://raw.githubusercontent.com/Epodonios/v2ray-configs/main/Splitted-By-Protocol/vless.txt",
    "https://raw.githubusercontent.com/miladtahanian/V2RayCFGDumper/main/config.txt",
    "https://raw.githubusercontent.com/pyavv/ProxyList/main/proxies.txt",
    "https://raw.githubusercontent.com/itsyebekhe/PSG/main/subscriptions/xray/normal/mix",
    "https://raw.githubusercontent.com/LalatinaHub/Mineral/master/result/nodes",
    "https://raw.githubusercontent.com/mermeroo/V2RAY-and-CLASH-configs/main/sub.txt",
    "https://t.me/s/v2ray_configs_pool",
    "https://t.me/s/DirectProxy",
]

CHANNEL_RE = re.compile(r"t\.me/(?:s/)?([A-Za-z0-9_]{4,})")
RAW_RE = re.compile(r"https://raw\.githubusercontent\.com/[\w.\-]+/[\w.\-]+/[\w.\-]+/[^\s)\"'<>]+")
GITHUB_QUERIES = ("v2ray configs", "vless configs", "free proxy subscription",
                  "v2ray collector", "telegram v2ray collector", "xray configs")
COMMON_PATHS = ("sub.txt", "all.txt", "configs.txt", "v2ray.txt", "mix", "sub",
                "All_Configs_Sub.txt", "list.txt", "nodes", "main.txt")


def classify(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "t.me" in host:
        return "telegram"
    if "github" in host or "raw.githubusercontent" in host or "gitlab" in host:
        return "github"
    return "web"


def github_repositories() -> list[str]:
    """Repository names from the public GitHub search API (no token needed)."""
    names: list[str] = []
    with httpx.Client(timeout=30, headers=UA, follow_redirects=True) as client:
        for query in GITHUB_QUERIES:
            try:
                response = client.get("https://api.github.com/search/repositories",
                                      params={"q": query, "sort": "updated", "per_page": 100})
            except (httpx.HTTPError, OSError):
                continue
            if response.status_code != 200:
                continue
            for item in response.json().get("items", []):
                full = item.get("full_name", "")
                if full and full not in names:
                    names.append(full)
    return names


def repo_candidates(full_name: str) -> list[str]:
    """Turn a repository into concrete URL candidates: its README links plus the
    paths these projects conventionally publish their subscription file at."""
    owner, _, repo = full_name.partition("/")
    found: list[str] = []
    for branch in ("main", "master"):
        try:
            with httpx.Client(timeout=20, headers=UA, follow_redirects=True) as client:
                readme = client.get(
                    f"https://raw.githubusercontent.com/{full_name}/{branch}/README.md")
        except (httpx.HTTPError, OSError):
            continue
        if readme.status_code == 200:
            text = readme.text[:400_000]
            found.extend(RAW_RE.findall(text))
            found.extend(f"https://t.me/s/{name}" for name in CHANNEL_RE.findall(text))
            break
    for path in COMMON_PATHS:
        found.append(f"https://raw.githubusercontent.com/{full_name}/main/{path}")
        found.append(f"https://raw.githubusercontent.com/{full_name}/master/{path}")
    return found


MAX_BYTES = 1_200_000


def fetch_limited(url: str, timeout: float = 20.0, limit: int = MAX_BYTES) -> tuple[int, str]:
    """Stream at most `limit` bytes: some of these files are tens of megabytes and
    reading them whole is what kills a small container."""
    with httpx.Client(timeout=timeout, follow_redirects=True, headers=UA) as client:
        with client.stream("GET", url) as response:
            if response.status_code != 200:
                return response.status_code, ""
            buffer = bytearray()
            for chunk in response.iter_bytes(chunk_size=65536):
                buffer.extend(chunk)
                if len(buffer) >= limit:
                    break
            return response.status_code, bytes(buffer).decode("utf-8", "ignore")


def check(url: str, timeout: float = 20.0) -> dict:
    started = time.monotonic()
    entry = {"url": url, "kind": classify(url), "ok": False, "configs": 0,
             "error": "", "checked_at": int(time.time())}
    try:
        status, text = fetch_limited(url, timeout=timeout)
        entry["status"] = status
        if status != 200:
            entry["error"] = f"HTTP {status}"
            return entry
        uris = extract_uris(text)
        del text
        if not uris:
            entry["error"] = "no parsable config"
            return entry
        parsed = [parse_line(uri) for uri in uris[:400]]
        good = [item for item in parsed if item]
        entry["configs"] = len(good)
        entry["ok"] = len(good) >= 3
        if not entry["ok"]:
            entry["error"] = "fewer than 3 usable configs"
    except (httpx.HTTPError, OSError, ValueError) as exc:
        entry["error"] = type(exc).__name__
    finally:
        entry["ms"] = int((time.monotonic() - started) * 1000)
    return entry


def load_catalogue() -> dict[str, dict]:
    if not CATALOG.exists():
        return {}
    try:
        data = json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {item["url"]: item for item in data.get("sources", []) if item.get("url")}


def save_catalogue(results: dict[str, dict], partial: bool) -> None:
    items = sorted(results.values(), key=lambda item: (not item["ok"], -item["configs"]))
    DATA.mkdir(parents=True, exist_ok=True)
    CATALOG.write_text(json.dumps({
        "generated_at": int(time.time()), "partial": partial,
        "total_checked": len(items),
        "working": sum(1 for item in items if item["ok"]),
        "sources": items,
    }, ensure_ascii=False, indent=1), encoding="utf-8")


def discover(rounds: int = 2, use_github_search: bool = False,
             budget: int = 700) -> list[dict]:
    """Resumable crawl: previously checked URLs are kept and skipped."""
    results = load_catalogue()
    checked = set(results)
    print(f"catalogue already holds {len(results)} checked places "
          f"({sum(1 for item in results.values() if item['ok'])} working)", flush=True)

    candidates: list[str] = [f"https://t.me/s/{name}" for name in TELEGRAM_SEEDS] + WEB_SEEDS
    if use_github_search:
        repos = github_repositories()
        print(f"github search: {len(repos)} repositories", flush=True)
        with ThreadPoolExecutor(max_workers=6) as pool:
            for found in pool.map(repo_candidates, repos):
                candidates.extend(found)

    frontier = [url for url in candidates if url not in checked]
    print(f"{len(frontier)} new candidates to test (budget {budget})", flush=True)

    processed = 0
    for round_index in range(rounds + 1):
        batch = frontier[: min(budget, len(frontier))]
        frontier = frontier[len(batch):]
        if not batch:
            break
        print(f"round {round_index}: checking {len(batch)}", flush=True)
        with ThreadPoolExecutor(max_workers=8) as pool:
            for entry in pool.map(check, batch):
                results[entry["url"]] = entry
                processed += 1
                if processed % 60 == 0:
                    save_catalogue(results, partial=True)
                    working = sum(1 for item in results.values() if item["ok"])
                    print(f"  …{processed} checked this run, {working} working overall", flush=True)
        # grow only from pages that already produced configs
        discovered: list[str] = []
        for url in batch:
            entry = results.get(url)
            if not entry or not entry["ok"] or entry["kind"] != "telegram":
                continue
            try:
                _, page = fetch_limited(url, timeout=20, limit=600_000)
            except (httpx.HTTPError, OSError):
                continue
            for name in CHANNEL_RE.findall(page):
                candidate = f"https://t.me/s/{name}"
                if candidate not in checked and candidate not in discovered \
                        and candidate not in frontier:
                    discovered.append(candidate)
        print(f"  fan-out found {len(discovered)} new telegram candidates", flush=True)
        frontier.extend(discovered)
        save_catalogue(results, partial=True)
        if not frontier:
            break
    save_catalogue(results, partial=False)
    return sorted(results.values(), key=lambda item: (not item["ok"], -item["configs"]))


def seed_database(entries: list[dict]) -> int:
    from app.db import session_scope
    from app.models import Source
    from sqlalchemy import select

    added = 0
    with session_scope() as db:
        for entry in entries:
            if not entry["ok"]:
                continue
            exists = db.scalar(select(Source).where(Source.url == entry["url"]))
            if exists:
                continue
            label = urlparse(entry["url"]).path.strip("/").split("/")[-1] or entry["kind"]
            db.add(Source(name=f"{entry['kind']} · {label}"[:60], url=entry["url"],
                          kind="url" if entry["kind"] == "web" else entry["kind"],
                          authorized=True, enabled=True))
            added += 1
    return added


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--budget", type=int, default=700,
                        help="how many new URLs to test in this run")
    parser.add_argument("--github-search", action="store_true",
                        help="also harvest repositories from the public GitHub search API")
    parser.add_argument("--seed", action="store_true", help="insert the verified ones as sources")
    args = parser.parse_args()
    entries = discover(args.rounds, args.github_search, args.budget)
    working = [e for e in entries if e["ok"]]
    total_configs = sum(e["configs"] for e in working)
    print(f"\nchecked {len(entries)} places · {len(working)} publish usable configs · "
          f"{total_configs} configs reachable · catalogue: {CATALOG}")
    if args.seed:
        print(f"inserted {seed_database(entries)} new source(s) into the database")
    return 0


if __name__ == "__main__":
    sys.exit(main())
