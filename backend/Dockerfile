FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/.cache/huggingface

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# CPU-only PyTorch: the default Linux wheel bundles GPU libraries (about 2 GB more)
# that a CPU server never uses.
RUN pip install --upgrade pip && pip install torch --index-url https://download.pytorch.org/whl/cpu

COPY pyproject.toml .
RUN pip install .

# Download the embedding and reranker models while building, so the first request is not slow.
# (Not fatal if the download fails here; the app then downloads them on first use.)
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; SentenceTransformer('BAAI/bge-small-en-v1.5'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')" \
    || echo "Model preload skipped"

COPY . .

EXPOSE 8000

# Apply database migrations, then start. Hosts like Render set $PORT; locally it falls back to 8000.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
