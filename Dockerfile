# JPEG image API: FastAPI + SQLite, served by uvicorn.
# Data (images.db and blobs/) lives in /data, so mount a volume there to keep it.

FROM python:3.14-slim

# uv, the same package manager used for local development
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PYTHONUNBUFFERED=1

# Install dependencies first (cached unless pyproject.toml or uv.lock change)
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Application code
COPY main.py database.py models.py schema.py ./
COPY utils ./utils

# Run as a non-root user; the database and blobs are written to /data
RUN useradd --create-home appuser && mkdir /data && chown appuser /data
USER appuser
ENV PATH="/opt/venv/bin:$PATH" \
    BLOB_DIR=/data/blobs
WORKDIR /data
VOLUME /data

EXPOSE 8000
CMD ["uvicorn", "main:app", "--app-dir", "/app", "--host", "0.0.0.0", "--port", "8000"]
