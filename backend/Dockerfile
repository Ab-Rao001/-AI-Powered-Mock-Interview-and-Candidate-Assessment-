FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend

WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
# Bake the sentence-embedding model (~90 MB) into the image so the API works offline.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/all-MiniLM-L6-v2', cache_dir='/app/backend/ml/cache')"
COPY backend /app/backend
COPY alembic.ini /app/alembic.ini
COPY scripts /app/scripts
RUN addgroup --system app && adduser --system --ingroup app --home /app app \
    && install -d -o app -g app /app/backend/storage/resumes /app/backend/storage/syllabi /app/backend/storage/reports \
    && chown -R app:app /app/backend /app/scripts /app/alembic.ini
USER app

EXPOSE 8000
CMD ["sh", "-c", "umask 077 && python /app/scripts/migrate.py && exec python -m uvicorn app.main:app --app-dir /app/backend --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=*"]
