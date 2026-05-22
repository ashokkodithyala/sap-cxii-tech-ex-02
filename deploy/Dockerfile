FROM python:3.12-slim AS builder

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# Download the embedding model during build so the container starts immediately.
# Without this it downloads ~90 MB from HuggingFace on every fresh container start.
ENV PYTHONPATH=/install/lib/python3.12/site-packages
ENV HF_HOME=/hf_cache
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

FROM python:3.12-slim

WORKDIR /app

RUN useradd --system --create-home appuser

COPY --from=builder /install /usr/local
COPY --from=builder /hf_cache /hf_cache
COPY --chown=appuser:appuser . .

RUN chown -R appuser:appuser /hf_cache

ENV HF_HOME=/hf_cache
USER appuser

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz')" || exit 1

EXPOSE 8000
ENTRYPOINT ["uvicorn", "src.app:app", "--host", "0.0.0.0", "--port", "8000"]
