FROM ghcr.io/astral-sh/uv:0.10.9 AS uv
FROM python:3.12-slim

COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY app app
COPY alembic.ini ./

RUN useradd --system --no-create-home --uid 10001 careeragent
USER careeragent
EXPOSE 8000
CMD ["python", "-m", "app"]
