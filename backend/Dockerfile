FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN addgroup --system bondforge && adduser --system --ingroup bondforge bondforge

COPY requirements.lock /app/requirements.lock
RUN pip install --disable-pip-version-check --no-cache-dir --require-hashes -r /app/requirements.lock

COPY alembic.ini /app/alembic.ini
COPY alembic /app/alembic
COPY app /app/app

USER bondforge

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
