FROM ghcr.io/astral-sh/uv:0.11.15 AS uv
FROM python:3.12.13-slim-bookworm AS dependencies
COPY --from=uv /uv /uvx /usr/local/bin/
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

FROM dependencies AS runtime
COPY novapryx novapryx
COPY alembic.ini .
COPY migrations migrations
RUN useradd --system --uid 10001 --no-create-home novapryx
USER novapryx
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
CMD ["uvicorn", "novapryx.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
