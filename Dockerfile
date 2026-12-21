FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APP_ENV=production
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -c constraints.txt -r requirements.txt
COPY scripts/models.py scripts/models.py
RUN python scripts/models.py
COPY backend/ backend/
COPY frontend/ frontend/
COPY data/halls.json data/programmes.json data/structured.json data/vector_index.json data/
COPY scripts/manage.py scripts/manage.py
RUN mkdir .runtime && chown 10001:10001 .runtime
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","uvicorn","backend.main:app","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers","--limit-concurrency","40"]
