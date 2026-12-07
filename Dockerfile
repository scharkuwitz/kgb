# KGB HTTP API (python -m kgb.api) in a container. Data is not in the image: compose.yaml bind-mounts ./data
# at /app/data (index kgb.sqlite, work/ folders, probe/). See README "Run with Docker".

# ---- build: dependencies from uv.lock into /app/.venv ----------------------------------------
FROM python:3.13-slim AS build

COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first, so a code change does not reinstall them.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# The package itself (editable, so kgb.config.ROOT is /app and data/ resolves to /app/data).
COPY kgb ./kgb
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ---- runtime: same base, no uv ---------------------------------------------------------------
FROM python:3.13-slim

WORKDIR /app
COPY --from=build /app /app

# Defaults for the container; compose.yaml sets the same, and real env vars beat .env lines (kgb.config).
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    KGB_DATA=/app/data \
    KGB_DB=/app/data/kgb.sqlite \
    KGB_WORK=/app/data/work \
    KGB_API_HOST=0.0.0.0 \
    KGB_API_PORT=8000

# Starts as root only to look at the mounted data folder: docker-entrypoint.sh then runs the API as the owner of
# that folder (or KGB_UID/KGB_GID), so the index and uploads are writable whoever unpacked the data on the host.
COPY docker-entrypoint.sh /usr/local/bin/kgb-entrypoint
RUN sed -i 's/\r$//' /usr/local/bin/kgb-entrypoint && chmod 755 /usr/local/bin/kgb-entrypoint && mkdir -p /app/data

EXPOSE 8000
# Healthy = serving AND the index has items: a wrong or empty data mount shows as "unhealthy" in `docker compose ps`.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import json, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4); assert json.load(r)['status'] == 'ok', 'index is empty'"]

ENTRYPOINT ["kgb-entrypoint"]
CMD ["python", "-m", "kgb.api"]
