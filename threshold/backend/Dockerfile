# THRESHOLD backend image.
# Build context is the threshold/ folder (not backend/), so the image can
# include the ML models that live next to the backend:
#   docker build -f backend/Dockerfile -t threshold-backend .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app/backend

# Install dependencies first so this layer is cached between code changes.
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install -r /app/backend/requirements.txt

# Application code and the ML pieces the backend imports at runtime.
COPY backend/ /app/backend/
COPY ml/models/ /app/ml/models/
COPY ml/saved_models/ /app/ml/saved_models/
# Real-data snapshot (loaded at startup when the database is empty).
COPY data/ /app/data/

# Run as an unprivileged user. The SQLite demo database is created inside
# /app/backend at startup, so that folder must be writable by this user.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)" || exit 1

# Shell form so ${PORT} (set by Render and most other hosts) is expanded.
# --proxy-headers lets redirects and URLs keep https behind the host's proxy.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
