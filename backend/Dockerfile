# syntax=docker/dockerfile:1

FROM python:3.11-slim AS builder

WORKDIR /build

COPY backend/mcp_server/requirements.txt .
RUN python -m pip install --no-cache-dir --prefix=/install -r requirements.txt


FROM python:3.11-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app:/app/backend

WORKDIR /app/backend

RUN groupadd -r app && useradd -r -g app -d /app app \
    && chown app:app /app /app/backend

COPY --from=builder /install /usr/local
COPY --chown=app:app backend/mcp_server/ /app/backend/mcp_server/

# Uncomment any of these if mcp_server/server.py imports app modules or reads datasets:
# COPY --chown=app:app backend/app/ /app/backend/app/
# COPY --chown=app:app backend/datasets/ /app/backend/datasets/

USER app

EXPOSE 8001

CMD ["python", "-c", "from fastapi import FastAPI; import uvicorn; from mcp_server.server import router; app = FastAPI(title='Twiggy Genie MCP'); app.include_router(router); uvicorn.run(app, host='0.0.0.0', port=8001)"]