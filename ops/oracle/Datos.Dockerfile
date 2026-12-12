FROM ghcr.io/astral-sh/uv:0.11.15 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app/ingest
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_DOTENV_DISABLED=1
COPY ingest/pyproject.toml ingest/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY db/migrations/ /app/db/migrations/
COPY ingest/ ./
RUN chmod -R a+rX /app/db *.py adapters config core prompts sources \
    && install -d -o 10001 -g 10001 -m 0700 /app/ingest/data/raw
USER 10001:10001
CMD ["/app/ingest/.venv/bin/python", "scheduler.py"]
