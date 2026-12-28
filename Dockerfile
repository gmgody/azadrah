# ---- آزادراه : production image -------------------------------------------
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    AZD_DATA_DIR=/data \
    PORT=8000

WORKDIR /app
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY tests ./tests
COPY deploy ./deploy
COPY pytest.ini ./

RUN useradd --create-home --uid 10001 azadrah \
 && mkdir -p /data && chown -R azadrah:azadrah /data /app
USER azadrah
VOLUME ["/data"]
EXPOSE 8000 7860

# $PORT is injected by most hosts (Hugging Face Spaces uses 7860, Render 10000),
# so the probe must follow it instead of assuming 8000.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" || exit 1

STOPSIGNAL SIGTERM
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='${FORWARDED_ALLOW_IPS:-*}' --workers 1 --no-server-header --timeout-graceful-shutdown 25"]
