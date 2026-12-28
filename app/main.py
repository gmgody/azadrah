"""AZADRAH application factory."""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db import init_db, shutdown_db
from .routers import ai_router, auth, health, owner, shop
from .seed import run_seed
from .services import ops, persistence, ratelimit
from .services.scheduler import scheduler

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)-7s %(name)s :: %(message)s")
log = logging.getLogger("azadrah")

STATIC = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    persistence.restore()          # ephemeral hosts: pull the last snapshot first
    init_db()
    summary = run_seed()
    log.info("seed: %s plan(s) priced, codes: %s", summary["plans"],
             list(summary["codes_generated"])[:3] or "already present")
    await scheduler.start()
    persistence.start()
    if ops.public_url():
        ops.register_self()
        log.info("ops: permanent address registered — %s", ops.public_url())
    log.info("%s %s ready (env=%s, refresh=%ss)", settings.app_name, settings.version,
             settings.env, settings.refresh_seconds)
    try:
        yield
    finally:
        await scheduler.stop()
        persistence.stop()         # final snapshot before the disk disappears
        shutdown_db()
        log.info("shutdown complete")


app = FastAPI(title=f"{settings.app_name} API", version=settings.version,
              lifespan=lifespan, docs_url="/api/docs", redoc_url=None,
              openapi_url="/api/openapi.json")

app.add_middleware(GZipMiddleware, minimum_size=700)
app.include_router(auth.router)
app.include_router(shop.router)
app.include_router(ai_router.router)
app.include_router(health.router)
app.include_router(owner.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def hardening(request: Request, call_next):
    started = time.perf_counter()
    client = (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
              or (request.client.host if request.client else "unknown"))
    allowed, retry_after = ratelimit.check(request.url.path, client, request.method)
    if not allowed:
        return JSONResponse({"detail": "درخواست‌های بیش از حد — چند لحظه صبر کنید."},
                            status_code=429, headers={"Retry-After": str(retry_after)})
    response = await call_next(request)
    elapsed = (time.perf_counter() - started) * 1000
    response.headers["X-Response-Time-ms"] = f"{elapsed:.1f}"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
        "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
    if request.url.path.startswith("/static/"):
        # assets are versioned by the deploy, so they can be cached hard
        response.headers["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
    elif request.url.path.startswith("/api/") or request.headers.get("x-forwarded-proto") == "https":
        response.headers["Cache-Control"] = "no-store"
    if request.headers.get("x-forwarded-proto") == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.get("/api/metrics", include_in_schema=False)
def metrics(format: str = "json"):
    """Public counters only — no secrets, safe for an uptime monitor.

    `?format=prometheus` returns the text exposition format Prometheus scrapes.
    """
    data = ops.metrics()
    if format != "prometheus":
        return data
    lines: list[str] = []
    for key, value in data.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            lines.append(f"azadrah_{key} {value}")
    for key, value in data["counts"].items():
        lines.append(f"azadrah_{key} {value}")
    from starlette.responses import PlainTextResponse
    return PlainTextResponse("\n".join(lines) + "\n",
                             media_type="text/plain; version=0.0.4")


@app.get("/healthz", include_in_schema=False)
def healthz():
    """Liveness without touching the database (what platforms poll)."""
    return {"status": "ok", "uptime_seconds": ops.metrics()["uptime_seconds"]}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/owner", include_in_schema=False)
def owner_page():
    return FileResponse(STATIC / "owner.html")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(STATIC / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/favicon.svg", include_in_schema=False)
def favicon():
    return FileResponse(STATIC / "favicon.svg", media_type="image/svg+xml")


@app.exception_handler(404)
async def not_found(request: Request, exc):        # noqa: ARG001
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "مسیر یافت نشد."}, status_code=404)
    return FileResponse(STATIC / "index.html")     # SPA deep links
