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

FROM base AS web
COPY backend/ backend/
COPY frontend/ frontend/
COPY data/halls.json data/programmes.json data/structured.json data/vector_index.json data/
COPY scripts/manage.py scripts/refresh.py scripts/
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","uvicorn","backend.main:app","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers","--limit-concurrency","40"]
