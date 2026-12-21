# The BuildSocial app image: one image for the API, the worker and the database migrations
# (docker-compose.prod.yml runs it three ways). The frontend has its own image: web.Dockerfile.
#
#   docker build -t buildsocial-app .
#
# Stage 1 installs the Python packages with uv; stage 2 is the image that runs, with Chromium for the image
# renderer, and no uv, compilers or build caches.

# ---------------------------------------------------------------- 1. Python packages
FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app

# Packages first (cached until uv.lock changes), then our own code. --frozen: exactly what uv.lock says.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY buildsocial ./buildsocial
# Installed as a link to /app/buildsocial (not copied into site-packages): the code finds examples/ and
# its prompts next to itself.
RUN uv sync --frozen --no-dev

# ---------------------------------------------------------------- 2. The image that runs
FROM python:3.12-slim-bookworm
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    BUILDSOCIAL_STORAGE_DIR=/data
WORKDIR /app

COPY --from=build /app/.venv /app/.venv
# Chromium for the image renderer: only the headless build (what Playwright uses without a window), plus the
# system libraries and fonts it needs (libatomic1: Playwright's own installer needs it). Installed as root,
# readable by the app user.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* /root/.cache

# Our code and the files it reads at runtime.
COPY buildsocial ./buildsocial
COPY migrations ./migrations
COPY examples ./examples
COPY alembic.ini models.yaml pyproject.toml README.md LICENSE ./

# Run as an ordinary user, not root. /data: uploads and caches when BUILDSOCIAL_STORAGE=local
# (production uses a GCS bucket instead).
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /data && chown app:app /data
USER app

EXPOSE 8000
# Answers when the API and its database are up (used by docker compose to order start-up).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)" || exit 1

# The API by default. Only the web server (Caddy) can reach it, so its forwarded headers are trusted.
# The worker:      buildsocial worker
# The migrations:  alembic upgrade head
CMD ["buildsocial", "api", "--host", "0.0.0.0", "--port", "8000", "--forwarded-allow-ips", "*"]
