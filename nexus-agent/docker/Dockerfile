# syntax=docker/dockerfile:1

FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN printf 'precedence ::ffff:0:0/96  100\n' >> /etc/gai.conf \
    && apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/pip \
    uv export --frozen --no-dev --no-emit-project --offline -o /tmp/requirements.txt \
    && python -m venv /app/.venv \
    && /app/.venv/bin/pip install --timeout 120 --retries 5 --no-deps --require-hashes -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt

ENV UV_NO_SYNC=1

COPY alembic.ini ./
COPY alembic/ ./alembic/
COPY scripts/ ./scripts/
COPY src/ ./src/

EXPOSE 8001

CMD ["uv", "run", "--no-sync", "uvicorn", "presentation.api.app:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8001"]
