"""Small JSON logging configuration for containerized PulseRisk services."""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import UTC, datetime


class JsonLogFormatter(logging.Formatter):
    """Emit allowlisted JSON without serializing arbitrary LogRecord data."""

    SAFE_FIELDS = (
        "event",
        "request_id",
        "http_method",
        "path",
        "status_code",
        "duration_ms",
        "error_type",
    )

    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.fromtimestamp(record.created, UTC).isoformat()
        payload = {
            "timestamp": timestamp,
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
            "service": "pulserisk-api",
        }
        for field in self.SAFE_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info and record.exc_info[0]:
            payload["exception_type"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging() -> None:
    """Configure application and Uvicorn loggers for stdout collection."""
    level_name = os.getenv("PULSERISK_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    default_format = (
        "json"
        if os.getenv("PULSERISK_ENV", "development").lower() == "production"
        else "text"
    )
    output_format = os.getenv(
        "PULSERISK_LOG_FORMAT",
        default_format,
    ).lower()

    handler = logging.StreamHandler(sys.stdout)
    if output_format == "json":
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        service_logger = logging.getLogger(logger_name)
        service_logger.handlers.clear()
        service_logger.addHandler(handler)
        service_logger.setLevel(level)
        service_logger.propagate = False



def configure_error_reporting() -> bool:
    """Enable optional backend-only Sentry reporting when an operator supplies a DSN."""
    dsn = os.getenv("PULSERISK_SENTRY_DSN", "").strip()
    if not dsn:
        return False

    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration

    sentry_sdk.init(
        dsn=dsn,
        environment=os.getenv("PULSERISK_ENV", "development"),
        integrations=[FastApiIntegration()],
        send_default_pii=False,
        max_request_body_size="never",
        include_local_variables=False,
        traces_sample_rate=0.0,
    )
    return True
