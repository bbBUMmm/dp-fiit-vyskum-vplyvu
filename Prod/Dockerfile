# syntax=docker/dockerfile:1
# The application: one process, one container. Python standard library plus
# waitress (a production WSGI server). Runs as an unprivileged user; the state
# is in /data (a volume), the data per pupil in /runs (./RUNS on the host), the
# configuration in /config (read-only).

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY content ./content
COPY static ./static
RUN useradd --system --uid 10001 --user-group --home-dir /srv --shell /usr/sbin/nologin vyskum \
 && mkdir -p /data /runs /backups /config \
 && chown -R vyskum:vyskum /data /runs /backups \
 && python -m compileall -q app
ENV APP_DATA_DIR=/data \
    APP_RUNS_DIR=/runs \
    TZ=Europe/Bratislava \
    APP_CONFIG=/config/config.toml \
    APP_HOST=0.0.0.0 \
    APP_PORT=8080 \
    APP_THREADS=48

# --- the tests run in the same image, against the same files (docker build --target test .)
FROM base AS test
COPY tests ./tests
RUN APP_TEST_MODE=1 python -m unittest discover -s tests -t tests

# --- what is deployed
FROM base AS runtime
USER vyskum
EXPOSE 8080
VOLUME ["/data", "/runs"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4).status == 200 else 1)"
CMD ["python", "-m", "app", "serve"]
