# ShopFloor Voice - one container, runs fully offline without keys.
FROM python:3.11.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SHOPFLOOR_DB=/app/var/shopfloor.db

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY data ./data
COPY scripts ./scripts

# Run as an unprivileged user; only var/ (database, backups) is writable.
RUN useradd --create-home --uid 10001 shopfloor \
    && mkdir -p /app/var \
    && chown -R shopfloor:shopfloor /app/var
USER shopfloor
VOLUME ["/app/var"]

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

# First start builds the plant history into the volume; later starts keep it.
CMD ["sh", "-c", "python -m app.demo_seed --db \"$SHOPFLOOR_DB\" --if-missing && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
