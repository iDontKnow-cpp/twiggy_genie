FROM python:3.11-slim AS builder

WORKDIR /build

COPY requirements.txt .
RUN python -m pip install --no-cache-dir --prefix=/install -r requirements.txt


FROM python:3.11-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app:/app/backend

WORKDIR /app/backend

RUN groupadd -r app && useradd -r -g app -d /app app \
    && chown app:app /app /app/backend

COPY --from=builder /install /usr/local
COPY --chown=app:app backend/app/ /app/backend/app/
COPY --chown=app:app backend/routes/ /app/backend/routes/
COPY --chown=app:app backend/datasets/ /app/backend/datasets/
COPY --chown=app:app backend/mcp_server/ /app/backend/mcp_server/
COPY --chown=app:app backend/seed.py backend/openapi.json /app/backend/

USER app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]