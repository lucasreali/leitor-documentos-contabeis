FROM python:3.12-slim-bookworm

# Tesseract (por, deu, fra, eng), poppler (pdf2image) e libs do OpenCV ficam só no container.
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-por tesseract-ocr-deu tesseract-ocr-fra tesseract-ocr-eng \
        poppler-utils libglib2.0-0 libgl1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

COPY . .
RUN uv sync --frozen

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn leitor.api.main:app --host 0.0.0.0 --port 8000"]
