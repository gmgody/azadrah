"""Environment-driven settings. Every knob has a production-safe default."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

DATA_DIR = Path(os.getenv("AZD_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _b(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _key() -> str:
    env = os.getenv("AZD_SECRET_KEY", "").strip()
    if env:
        return env
    path = DATA_DIR / "secret.key"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    value = secrets.token_urlsafe(48)
    path.write_text(value, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return value


def _ints(name: str, default: str) -> tuple[int, ...]:
    raw = os.getenv(name, default)
    return tuple(sorted({int(x) for x in raw.split(",") if x.strip()}))


_DEFAULT_GITHUB_SOURCES = (
    "https://raw.githubusercontent.com/ALIILAPRO/v2rayNG-Config/main/server.txt",
    "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/v2ray.txt",
    "https://raw.githubusercontent.com/mahdibland/ShadowsocksAggregator/master/Eternity.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/All_Configs_Sub.txt",
    "https://raw.githubusercontent.com/freefq/free/master/v2",
)


class Settings:
    app_name = os.getenv("AZD_APP_NAME", "آزادراه")
    version = "1.0.0"
    env = os.getenv("AZD_ENV", "development")
    data_dir = DATA_DIR
    secret_key = _key()

    owner_key = os.getenv("AZD_OWNER_KEY", "")
    owner_username = os.getenv("AZD_OWNER_USERNAME", "owner")

    card_number = os.getenv("AZD_CARD_NUMBER", "6037991928521081")
    card_holder = os.getenv("AZD_CARD_HOLDER", "")
    eitaa_id = os.getenv("AZD_EITAA_ID", "Tp11zz")

    price_base_toman = int(os.getenv("AZD_PRICE_BASE", "500000"))
    price_base_gb = float(os.getenv("AZD_PRICE_BASE_GB", "2"))
    volume_exponent = float(os.getenv("AZD_PRICE_VOL_EXP", "0.55"))
    time_exponent = float(os.getenv("AZD_PRICE_TIME_EXP", "0.35"))
    round_to = int(os.getenv("AZD_PRICE_ROUND", "10000"))

    volumes_gb = _ints("AZD_VOLUMES", "2,5,10,20,30,50,100")
    durations_days = _ints("AZD_DURATIONS", "1,7,15,30")

    test_quota_bytes = int(os.getenv("AZD_TEST_QUOTA_BYTES", str(50 * 1024 * 1024)))
    test_ttl_hours = int(os.getenv("AZD_TEST_TTL_HOURS", "24"))

    refresh_seconds = int(os.getenv("AZD_REFRESH_SECONDS", "60"))
    probe_attempts = int(os.getenv("AZD_PROBE_ATTEMPTS", "1"))
    probe_timeout = float(os.getenv("AZD_PROBE_TIMEOUT", "3.0"))
    fetch_timeout = float(os.getenv("AZD_FETCH_TIMEOUT", "15"))
    max_fetch_bytes = int(os.getenv("AZD_FETCH_MAX_BYTES", "3000000"))
    failure_threshold = int(os.getenv("AZD_FAILURE_THRESHOLD", "3"))
    probe_workers = int(os.getenv("AZD_PROBE_WORKERS", "16"))
    require_authorized_sources = _b("AZD_REQUIRE_AUTHORIZED_SOURCES", True)

    # ---- fully automatic inventory from public free-config repositories ----
    # these repositories publish their lists publicly and free of charge; the
    # engine re-reads them every AZD_REFRESH_SECONDS and re-probes the configs,
    # so nobody has to touch anything. Point AZD_GITHUB_SOURCES elsewhere (or
    # set AZD_AUTO_GITHUB=0) to use only your own authorised sources.
    auto_github = _b("AZD_AUTO_GITHUB", True)
    github_sources = tuple(
        u.strip() for u in os.getenv("AZD_GITHUB_SOURCES", ",".join(_DEFAULT_GITHUB_SOURCES)).split(",")
        if u.strip())
    max_configs_per_source = int(os.getenv("AZD_MAX_CONFIGS_PER_SOURCE", "300"))
    probe_batch = int(os.getenv("AZD_PROBE_BATCH", "48"))
    # hundreds of sources cannot all be read in one minute: rotate a few per cycle
    sources_per_cycle = int(os.getenv("AZD_SOURCES_PER_CYCLE", "6"))
    # keep the SQLite file (and every probe/query) bounded no matter how many
    # sources exist; existing rows keep being re-validated, new ones stop at the cap
    max_inventory = int(os.getenv("AZD_MAX_INVENTORY", "20000"))
    probe_recheck_seconds = int(os.getenv("AZD_PROBE_RECHECK_SECONDS", "600"))

    codes_per_plan = int(os.getenv("AZD_CODES_PER_PLAN", "300"))
    code_ttl_days = int(os.getenv("AZD_CODE_TTL_DAYS", "45"))
    code_attempt_limit = int(os.getenv("AZD_CODE_ATTEMPTS_PER_HOUR", "5"))

    ai_timeout = float(os.getenv("AZD_AI_TIMEOUT", "45"))
    ai_daily_limit = int(os.getenv("AZD_AI_DAILY_LIMIT", "40"))
    ai_max_tokens = int(os.getenv("AZD_AI_MAX_TOKENS", "1200"))

    mirrors = tuple(m.strip() for m in os.getenv("AZD_MIRRORS", "").split(",") if m.strip())
    # a permanent address that never changes and always lists the live tunnels
    portal_url = os.getenv("AZD_PORTAL_URL", "https://azadrah.deed.page/")
    eitaa_channel = os.getenv("AZD_EITAA_CHANNEL", f"https://eitaa.com/{eitaa_id}")

    registration_open = _b("AZD_REGISTRATION_OPEN", True)
    cookie_secure = _b("AZD_COOKIE_SECURE", False)


settings = Settings()
