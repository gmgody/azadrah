"""AI hub: 25 providers, one OpenAI-compatible chat interface.

Design notes
------------
* A provider is usable as soon as *its* key exists in the environment (or was
  added through the owner console). Nothing here needs a paid plan: the
  free-tier-friendly ones are marked in FREE_TIER_HINTS.
* Every call walks a chain: the explicitly requested provider first (if awake),
  then the healthiest configured providers ordered by recent success and
  latency. A failure is recorded in a per-provider circuit breaker.
* Requests are capped (max_tokens, timeout) and each user has a daily message
  budget, so an unattended deployment cannot burn a free quota overnight.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

from ..config import settings
from ..models import AiUsageLog, Setting
from ..secrets_box import open_sealed, seal

log = logging.getLogger("azadrah.ai")


@dataclass(frozen=True)
class Provider:
    slug: str
    name: str
    kind: str                       # openai | anthropic | gemini
    base_url: str
    key_env: str
    models: tuple[str, ...]
    free_tier: str = ""


FREE_TIER_HINTS = {
    "gemini": "کلید رایگان از Google AI Studio",
    "groq": "سهمیهٔ رایگان روزانه",
    "mistral": "پلن رایگان آزمایشی",
    "cerebras": "سهمیهٔ رایگان",
    "openrouter": "مدل‌های :free",
    "huggingface": "Inference رایگان",
    "cloudflare": "۱۰هزار نورون رایگان روزانه",
    "nvidia": "اعتبار رایگان NIM",
    "ollama": "کاملاً محلی و رایگان",
    "lmstudio": "کاملاً محلی و رایگان",
}

PROVIDERS: dict[str, Provider] = {p.slug: p for p in [
    Provider("openai", "OpenAI", "openai", "https://api.openai.com/v1", "OPENAI_API_KEY",
             ("gpt-4o-mini", "gpt-4.1-mini", "gpt-4o")),
    Provider("anthropic", "Anthropic", "anthropic", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY",
             ("claude-3-5-haiku-latest", "claude-sonnet-4-5")),
    Provider("gemini", "Google Gemini", "gemini", "https://generativelanguage.googleapis.com/v1beta",
             "GEMINI_API_KEY", ("gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-pro"),
             FREE_TIER_HINTS["gemini"]),
    Provider("groq", "Groq", "openai", "https://api.groq.com/openai/v1", "GROQ_API_KEY",
             ("llama-3.3-70b-versatile", "llama-3.1-8b-instant"), FREE_TIER_HINTS["groq"]),
    Provider("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY",
             ("deepseek/deepseek-chat-v3-0324:free", "meta-llama/llama-3.3-70b-instruct:free"),
             FREE_TIER_HINTS["openrouter"]),
    Provider("mistral", "Mistral", "openai", "https://api.mistral.ai/v1", "MISTRAL_API_KEY",
             ("mistral-small-latest", "open-mistral-nemo"), FREE_TIER_HINTS["mistral"]),
    Provider("deepseek", "DeepSeek", "openai", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY",
             ("deepseek-chat", "deepseek-reasoner")),
    Provider("xai", "xAI Grok", "openai", "https://api.x.ai/v1", "XAI_API_KEY",
             ("grok-2-latest", "grok-beta")),
    Provider("together", "Together AI", "openai", "https://api.together.xyz/v1", "TOGETHER_API_KEY",
             ("meta-llama/Llama-3.3-70B-Instruct-Turbo", "Qwen/Qwen2.5-72B-Instruct-Turbo")),
    Provider("fireworks", "Fireworks", "openai", "https://api.fireworks.ai/inference/v1",
             "FIREWORKS_API_KEY", ("accounts/fireworks/models/llama-v3p3-70b-instruct",)),
    Provider("cerebras", "Cerebras", "openai", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY",
             ("llama-3.3-70b", "llama3.1-8b"), FREE_TIER_HINTS["cerebras"]),
    Provider("hyperbolic", "Hyperbolic", "openai", "https://api.hyperbolic.xyz/v1", "HYPERBOLIC_API_KEY",
             ("meta-llama/Meta-Llama-3.1-70B-Instruct",)),
    Provider("novita", "Novita AI", "openai", "https://api.novita.ai/v3/openai", "NOVITA_API_KEY",
             ("meta-llama/llama-3.3-70b-instruct",)),
    Provider("sambanova", "SambaNova", "openai", "https://api.sambanova.ai/v1", "SAMBANOVA_API_KEY",
             ("Meta-Llama-3.3-70B-Instruct",)),
    Provider("cohere", "Cohere", "openai", "https://api.cohere.ai/compatibility/v1", "COHERE_API_KEY",
             ("command-r-plus-08-2024", "command-r7b-12-2024")),
    Provider("perplexity", "Perplexity", "openai", "https://api.perplexity.ai", "PERPLEXITY_API_KEY",
             ("sonar", "sonar-pro")),
    Provider("huggingface", "Hugging Face", "openai",
             "https://router.huggingface.co/v1", "HF_TOKEN",
             ("meta-llama/Llama-3.3-70B-Instruct",), FREE_TIER_HINTS["huggingface"]),
    Provider("nvidia", "NVIDIA NIM", "openai", "https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY",
             ("meta/llama-3.3-70b-instruct",), FREE_TIER_HINTS["nvidia"]),
    Provider("moonshot", "Moonshot Kimi", "openai", "https://api.moonshot.cn/v1", "MOONSHOT_API_KEY",
             ("moonshot-v1-8k",)),
    Provider("zhipu", "Zhipu GLM", "openai", "https://open.bigmodel.cn/api/paas/v4", "ZHIPU_API_KEY",
             ("glm-4-flash", "glm-4-plus")),
    Provider("qwen", "Alibaba Qwen", "openai",
             "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "QWEN_API_KEY",
             ("qwen-plus", "qwen-turbo")),
    Provider("cloudflare", "Cloudflare Workers AI", "openai",
             "https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1", "CLOUDFLARE_API_TOKEN",
             ("@cf/meta/llama-3.3-70b-instruct-fp8-fast",), FREE_TIER_HINTS["cloudflare"]),
    Provider("azure", "Azure OpenAI", "openai", "", "AZURE_OPENAI_KEY", ("gpt-4o-mini",)),
    Provider("ollama", "Ollama (local)", "openai", "http://127.0.0.1:11434/v1", "OLLAMA_API_KEY",
             ("llama3.2", "qwen2.5"), FREE_TIER_HINTS["ollama"]),
    Provider("lmstudio", "LM Studio (local)", "openai", "http://127.0.0.1:1234/v1", "LMSTUDIO_API_KEY",
             ("local-model",), FREE_TIER_HINTS["lmstudio"]),
]}

FALLBACK_ORDER = ("gemini", "groq", "cerebras", "openrouter", "mistral", "huggingface",
                  "nvidia", "cloudflare", "openai", "anthropic", "deepseek", "ollama")


@dataclass
class Breaker:
    failures: int = 0
    opened_at: float = 0.0
    last_latency_ms: float = 0.0
    successes: int = 0
    last_error: str = ""

    def available(self) -> bool:
        if self.failures < 3:
            return True
        return (time.time() - self.opened_at) > 120          # half-open after 2 min

    def ok(self, latency_ms: float) -> None:
        self.failures = 0
        self.successes += 1
        self.last_latency_ms = latency_ms

    def fail(self, reason: str = "") -> None:
        self.failures += 1
        self.opened_at = time.time()
        self.last_error = reason


_breakers: dict[str, Breaker] = {slug: Breaker() for slug in PROVIDERS}


def key_for(db, provider: Provider) -> str:
    import os
    env_value = os.getenv(provider.key_env, "").strip()
    if env_value:
        return env_value
    row = db.get(Setting, f"ai_key:{provider.slug}")
    return open_sealed(row.value) if row else ""


def set_key(db, slug: str, key: str) -> None:
    row = db.get(Setting, f"ai_key:{slug}")
    if row is None:
        db.add(Setting(key=f"ai_key:{slug}", value=seal(key)))
    else:
        row.value = seal(key)


LOCAL_ONLY = {"ollama", "lmstudio"}


def base_url_for(db, provider: Provider) -> str:
    # an explicit override lets the operator point a provider at a self-hosted
    # OpenAI-compatible endpoint (vLLM, LiteLLM, a proxy …)
    override = db.get(Setting, f"ai_base:{provider.slug}")
    if override is not None and override.value:
        return open_sealed(override.value).rstrip("/")
    import os
    env_base = os.getenv(f"{provider.slug.upper()}_BASE_URL", "").strip()
    if env_base:
        return env_base.rstrip("/")
    if provider.slug in LOCAL_ONLY:
        # a local model server is never assumed to be running: opt in explicitly
        return ""
    url = provider.base_url
    if "{account}" in url:
        account = db.get(Setting, "ai:cloudflare_account")
        url = url.replace("{account}", open_sealed(account.value) if account else "")
    if provider.slug == "azure":
        row = db.get(Setting, "ai:azure_endpoint")
        url = open_sealed(row.value) if row else ""
    return url.rstrip("/")


def configured_slugs(db) -> list[str]:
    """Providers that can actually be called right now.

    A key alone is not enough: the base URL must resolve to a real endpoint, and
    a local Ollama/LM Studio instance is only counted when it was pointed at
    explicitly (env `<SLUG>_BASE_URL` or an owner override).
    """
    out = []
    for provider in PROVIDERS.values():
        base = base_url_for(db, provider)
        if not base:
            continue
        if provider.slug in LOCAL_ONLY or key_for(db, provider):
            out.append(provider.slug)
    return out


# ------------------------------------------------------------------ calls ----
class ProviderError(Exception):
    def __init__(self, slug: str, message: str, status: int = 0):
        super().__init__(message)
        self.slug = slug
        self.message = message
        self.status = status


def _call_openai(client: httpx.Client, provider: Provider, base: str, key: str, model: str,
                 messages: list[dict], temperature: float) -> tuple[str, dict]:
    headers = {"content-type": "application/json"}
    if key:
        headers["authorization"] = f"Bearer {key}"
    body = {"model": model, "messages": messages, "temperature": temperature,
            "max_tokens": settings.ai_max_tokens}
    res = client.post(f"{base}/chat/completions", json=body, headers=headers)
    if res.status_code >= 400:
        raise ProviderError(provider.slug, f"HTTP {res.status_code}", res.status_code)
    data = res.json()
    text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
    usage = data.get("usage") or {}
    return text.strip(), {"prompt_tokens": int(usage.get("prompt_tokens") or 0),
                          "completion_tokens": int(usage.get("completion_tokens") or 0)}


def _call_anthropic(client: httpx.Client, provider: Provider, base: str, key: str, model: str,
                    messages: list[dict], temperature: float) -> tuple[str, dict]:
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    convo = [m for m in messages if m["role"] != "system"]
    res = client.post(f"{base}/messages",
                      json={"model": model, "max_tokens": settings.ai_max_tokens,
                            "temperature": temperature,
                            **({"system": system} if system else {}), "messages": convo},
                      headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                               "content-type": "application/json"})
    if res.status_code >= 400:
        raise ProviderError(provider.slug, f"HTTP {res.status_code}", res.status_code)
    data = res.json()
    text = "".join(part.get("text", "") for part in data.get("content", []))
    usage = data.get("usage") or {}
    return text.strip(), {"prompt_tokens": int(usage.get("input_tokens") or 0),
                          "completion_tokens": int(usage.get("output_tokens") or 0)}


def _call_gemini(client: httpx.Client, provider: Provider, base: str, key: str, model: str,
                 messages: list[dict], temperature: float) -> tuple[str, dict]:
    contents = [{"role": "model" if m["role"] == "assistant" else "user",
                 "parts": [{"text": m["content"]}]}
                for m in messages if m["role"] != "system"]
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    body = {"contents": contents, "generationConfig": {"temperature": temperature,
                                                       "maxOutputTokens": settings.ai_max_tokens}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    res = client.post(f"{base}/models/{model}:generateContent",
                      json=body, headers={"x-goog-api-key": key, "content-type": "application/json"})
    if res.status_code >= 400:
        raise ProviderError(provider.slug, f"HTTP {res.status_code}", res.status_code)
    data = res.json()
    candidates = data.get("candidates") or [{}]
    text = "".join(part.get("text", "") for part in
                   candidates[0].get("content", {}).get("parts", []))
    usage = data.get("usageMetadata") or {}
    return text.strip(), {"prompt_tokens": int(usage.get("promptTokenCount") or 0),
                          "completion_tokens": int(usage.get("candidatesTokenCount") or 0)}


_KINDS = {"openai": _call_openai, "anthropic": _call_anthropic, "gemini": _call_gemini}


def call_provider(db, slug: str, messages: list[dict], model: str = "",
                  temperature: float = 0.6, timeout: float | None = None) -> tuple[str, dict, int]:
    provider = PROVIDERS.get(slug)
    if provider is None:
        raise ProviderError(slug, "ارائه‌دهندهٔ ناشناخته")
    key = key_for(db, provider)
    base = base_url_for(db, provider)
    if not base:
        raise ProviderError(slug, "آدرس سرویس تنظیم نشده", 503)
    if not key and provider.slug not in {"ollama", "lmstudio"}:
        raise ProviderError(slug, "کلید/آدرس سرویس تنظیم نشده", 503)
    chosen_model = model or provider.models[0]
    if chosen_model not in provider.models:
        chosen_model = provider.models[0]
    started = time.perf_counter()
    with httpx.Client(timeout=timeout or settings.ai_timeout, follow_redirects=False) as client:
        text, usage = _KINDS[provider.kind](client, provider, base, key, chosen_model,
                                            messages, temperature)
    latency = round((time.perf_counter() - started) * 1000, 1)
    if not text:
        raise ProviderError(slug, "پاسخ خالی از سرویس‌دهنده")
    return text, usage, int(latency)


def order_for(db, preferred: str = "") -> list[str]:
    configured = [slug for slug in configured_slugs(db) if _breakers[slug].available()]
    if not configured:
        return []
    if preferred and preferred in configured:
        return [preferred] + [s for s in configured if s != preferred]
    rank = {slug: index for index, slug in enumerate(FALLBACK_ORDER)}
    return sorted(configured, key=lambda s: (rank.get(s, 99), _breakers[s].failures,
                                             _breakers[s].last_latency_ms))


def chat(db, user, messages: list[dict], preferred: str = "", model: str = "",
         temperature: float = 0.6) -> dict:
    order = order_for(db, preferred)
    if not order:
        raise ProviderError("", "هیچ سرویس‌دهندهٔ هوش مصنوعی پیکربندی نشده است", 503)
    attempts: list[dict] = []
    for slug in order:
        try:
            text, usage, latency = call_provider(db, slug, messages, model, temperature)
        except ProviderError as exc:
            _breakers[slug].fail(exc.message)
            attempts.append({"provider": slug, "error": exc.message})
            db.add(AiUsageLog(user_id=user.id, provider=slug, model=model or "-", ok=False,
                              error=exc.message[:200]))
            continue
        except Exception as exc:                       # noqa: BLE001 - never 500 the chat
            _breakers[slug].fail(type(exc).__name__)
            attempts.append({"provider": slug, "error": type(exc).__name__})
            continue
        _breakers[slug].ok(latency)
        db.add(AiUsageLog(user_id=user.id, provider=slug, model=model or PROVIDERS[slug].models[0],
                          ok=True, prompt_tokens=usage.get("prompt_tokens", 0),
                          completion_tokens=usage.get("completion_tokens", 0), latency_ms=latency))
        return {"reply": text, "provider": slug, "provider_name": PROVIDERS[slug].name,
                "model": model or PROVIDERS[slug].models[0], "latency_ms": latency,
                "usage": usage, "attempts": attempts,
                "fallback_used": bool(attempts)}
    raise ProviderError("", "همهٔ سرویس‌دهنده‌ها در دسترس نیستند", 503)


def daily_budget_left(user) -> int:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    used = user.ai_count if user.ai_day == today else 0
    return max(0, settings.ai_daily_limit - used)


def consume_budget(user) -> int:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if user.ai_day != today:
        user.ai_day = today
        user.ai_count = 0
    user.ai_count += 1
    return max(0, settings.ai_daily_limit - user.ai_count)


def catalog(db) -> list[dict]:
    ready = set(configured_slugs(db))
    return [{"slug": p.slug, "name": p.name, "models": list(p.models), "kind": p.kind,
             "configured": slug in ready,
             "free_tier": p.free_tier,
             "health": {"failures": _breakers[slug].failures,
                        "last_latency_ms": _breakers[slug].last_latency_ms}}
            for slug, p in PROVIDERS.items()]
