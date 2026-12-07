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

# Runs as a non-root user; compose.yaml can switch the uid/gid to the owner of the mounted data folder.
RUN useradd --uid 1000 --user-group --no-create-home --home-dir /app kgb \
    && mkdir -p /app/data && chown kgb:kgb /app/data
USER kgb

EXPOSE 8000
# Healthy = serving AND the index has items: a wrong or empty data mount shows as "unhealthy" in `docker compose ps`.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import json, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4); assert json.load(r)['status'] == 'ok', 'index is empty'"]

CMD ["python", "-m", "kgb.api"]
