FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY scripts ./scripts
COPY alembic.ini events.jsonl ./

RUN useradd --create-home appuser
USER appuser

EXPOSE 8000

# Migrations are NOT run on start. They are a separate, explicit release
# step (`docker run ... alembic upgrade head`) using the direct connection,
# so rolling the app back never touches the schema or ingested data.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
