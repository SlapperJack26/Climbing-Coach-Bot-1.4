FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/app/data/coach.db

WORKDIR /app

COPY pyproject.toml ./
COPY bot ./bot
COPY agent ./agent
COPY core ./core

RUN pip install --no-cache-dir . \
    && mkdir -p /app/data

RUN useradd -m botuser && chown -R botuser:botuser /app
USER botuser

CMD ["python", "-m", "bot.main"]
