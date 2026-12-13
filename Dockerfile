# syntax=docker/dockerfile:1

ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE} AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /build

COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install --upgrade pip \
    && python -m pip install --user --no-cache-dir ".[api]"

FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH="/home/pulserisk/.local/bin:${PATH}" \
    PULSERISK_ENV=production

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin pulserisk
WORKDIR /app

COPY --from=builder --chown=pulserisk:pulserisk /root/.local /home/pulserisk/.local
COPY --chown=pulserisk:pulserisk alembic ./alembic
COPY --chown=pulserisk:pulserisk alembic.ini ./alembic.ini
COPY --chown=pulserisk:pulserisk src ./src

USER pulserisk
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=35s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health/live', timeout=3)" || exit 1

CMD ["python", "-m", "uvicorn", "pulserisk.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-keep-alive", "15", "--timeout-graceful-shutdown", "30", "--no-access-log"]
