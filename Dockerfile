FROM python:3.12-slim-bookworm AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APP_ENV=production
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -c constraints.txt -r requirements.txt
COPY scripts/models.py scripts/models.py
RUN python scripts/models.py
RUN mkdir .runtime && chown 10001:10001 .runtime

FROM base AS refresh
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers RAGAS_PYTHON=/opt/judge/bin/python
COPY requirements-crawler.txt requirements-ragas.txt ./
RUN pip install --no-cache-dir -c constraints.txt -r requirements-crawler.txt
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && python -m playwright install --with-deps chromium --only-shell && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/judge && /opt/judge/bin/pip install --no-cache-dir -r requirements-ragas.txt
COPY backend/ backend/
COPY scripts/*.py scripts/
COPY frontend/ragas-sample.json frontend/
COPY tests/questions.tsv tests/
COPY data/halls.json data/programmes.json data/structured.json data/vector_index.json data/
USER 10001:10001
CMD ["python","-m","scripts.refresh","run"]

FROM base AS site
COPY backend/ backend/
COPY frontend/ frontend/
COPY data/halls.json data/programmes.json data/structured.json data/vector_index.json data/
COPY scripts/manage.py scripts/refresh.py scripts/
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","uvicorn","backend.main:app","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers","--limit-concurrency","40"]

FROM site AS lambda
USER root
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter
# Lambda supplies a non-root user, and only /tmp is writable.
RUN rmdir /app/.runtime && ln -s /tmp /app/.runtime
ENV HOME=/tmp AWS_LWA_PORT=8000 AWS_LWA_READINESS_CHECK_PATH=/healthz \
    AWS_LWA_ASYNC_INIT=true CAMPUSBOT_CLOUD_RELEASE=1 CAMPUSBOT_MONTHLY=1 \
    LLM_PROVIDER=groq MALLOC_ARENA_MAX=2 MALLOC_TRIM_THRESHOLD_=65536 \
    RAYON_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1

# Keep the original web image as the default for Render.
FROM site AS web
