FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml ./
RUN mkdir -p app && touch app/__init__.py \
    && pip install ".[dev]" \
    && rm -rf app

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./alembic.ini
COPY tests ./tests

RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /var/insighted/ephemeral_uploads /tmp/insighted-dev-outbox \
    && chmod 700 /var/insighted/ephemeral_uploads /tmp/insighted-dev-outbox \
    && chown -R appuser:appuser /app /var/insighted/ephemeral_uploads /tmp/insighted-dev-outbox

USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
