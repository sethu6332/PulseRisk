import json
import logging

from pulserisk.runtime.logging import JsonLogFormatter


def test_json_formatter_emits_allowlisted_request_fields_only():
    record = logging.LogRecord(
        name="pulserisk.api",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="http_request_completed",
        args=(),
        exc_info=None,
    )
    record.event = "http_request_completed"
    record.request_id = "request-123"
    record.path = "/api/health/ready"
    record.status_code = 200
    record.authorization = "must-never-appear"
    payload = json.loads(JsonLogFormatter().format(record))
    assert payload["event"] == "http_request_completed"
    assert payload["request_id"] == "request-123"
    assert payload["status_code"] == 200
    assert "authorization" not in payload
    assert "must-never-appear" not in json.dumps(payload)


def test_error_reporting_is_disabled_without_an_operator_supplied_dsn(monkeypatch):
    from pulserisk.runtime.logging import configure_error_reporting

    monkeypatch.delenv("PULSERISK_SENTRY_DSN", raising=False)
    assert configure_error_reporting() is False
