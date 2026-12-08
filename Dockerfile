# syntax=docker/dockerfile:1
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
COPY --from=ghcr.io/astral-sh/uv:0.9@sha256:538e0b39736e7feae937a65983e49d2ab75e1559d35041f9878b7b7e51de91e4 /uv /usr/local/bin/uv
# Local OCR (Tesseract 5 with English, German and French models) and the fonts the synthetic
# document generator draws with. Versions are pinned so OCR output, and so the eval, is reproducible.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr=5.5.0-1+b1 tesseract-ocr-eng tesseract-ocr-deu=1:4.1.0-2 tesseract-ocr-fra=1:4.1.0-2 \
      fonts-dejavu-core=2.37-8 fonts-liberation=1:2.1.5-3 \
 && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    OMP_THREAD_LIMIT=1 \
    PATH=/opt/venv/bin:$PATH
WORKDIR /app
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app \
 && mkdir /exports && chown app /exports

# --- dependencies first (cached layer), then the project itself ---
FROM base AS build
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./
COPY data ./data
RUN uv sync --frozen --no-dev

# --- production image: no compilers, no test tools, non-root ---
FROM build AS runtime
USER app
CMD ["idp", "--help"]

# --- dev/test image: adds pytest, mypy, ruff, pip-audit ---
FROM build AS dev
RUN uv sync --frozen
COPY tests ./tests
COPY eval ./eval
RUN chown -R app /app
USER app
CMD ["pytest"]
