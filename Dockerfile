# syntax=docker/dockerfile:1
FROM python:3.12-slim AS builder

WORKDIR /build
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock --prefix=/install

FROM python:3.12-slim

RUN addgroup --system tableturn && adduser --system --ingroup tableturn tableturn

WORKDIR /app
COPY --from=builder /install /usr/local
COPY tableturn ./tableturn
COPY alembic.ini ./alembic.ini
COPY alembic ./alembic
COPY seed ./seed

RUN mkdir -p /data && chown -R tableturn:tableturn /app /data

ENV HOST=0.0.0.0 \
    PORT=8001 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

VOLUME ["/data"]
EXPOSE 8001

USER tableturn

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8001\")}/ready')"

CMD ["sh", "-c", "exec uvicorn tableturn.app:app --host \"$HOST\" --port \"$PORT\""]
