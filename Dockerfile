# syntax=docker/dockerfile:1
# Sydney Social fixture calendar: web app (gunicorn) and scheduler share this image.
# See docs/deployment.md.

ARG PYTHON_VERSION=3.13

# --- build: resolve dependencies and install the app into a virtualenv -------
FROM python:${PYTHON_VERSION}-slim AS build
RUN pip install --no-cache-dir uv==0.13.5

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src

# Dependencies first, so code changes don't invalidate this layer.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --extra server --no-install-project

COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra server --no-editable

# --- runtime: just Python and the virtualenv, running as a non-root user -----
FROM python:${PYTHON_VERSION}-slim

RUN useradd --system --uid 10001 --create-home --shell /usr/sbin/nologin app \
 && mkdir /data && chown app:app /data

COPY --from=build /app/.venv /app/.venv

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    FLASK_APP=sydsocial_ics.web \
    FLASK_DATABASE=/data/sydsocial.sqlite3

USER app
WORKDIR /data
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]

# Fetching a team page can take a few seconds, so allow 30s per request.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--timeout", "30", \
     "--access-logfile", "-", "sydsocial_ics.web:create_app()"]
