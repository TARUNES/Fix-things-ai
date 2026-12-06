# One image for the whole product: API, voice WebSocket, operator PWA, supervisor console.
FROM python:3.12-slim AS build
WORKDIR /src
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY pyproject.toml ./
COPY app ./app
RUN pip wheel --wheel-dir /wheels .

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY --from=build /wheels /wheels
RUN pip install /wheels/*.whl && rm -rf /wheels \
 && useradd --create-home --uid 10001 app
COPY app ./app
COPY web ./web
COPY data/seed ./data/seed
COPY data/corpus ./data/corpus
USER app
EXPOSE 8080
# Single worker: calls and the live console share in-process state (see README).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --ws-ping-interval 20 --ws-ping-timeout 30"]
