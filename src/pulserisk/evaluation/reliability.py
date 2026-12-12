"""Failure classification and bounded retry policy for provider tests."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")
TRANSIENT_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}


def is_transient_failure(error: BaseException, status_code: int | None = None) -> bool:
    if status_code is not None:
        return status_code in TRANSIENT_STATUS_CODES
    return isinstance(error, (TimeoutError, ConnectionError, OSError))


def classify_failure(error: BaseException, status_code: int | None = None) -> str:
    if status_code in TRANSIENT_STATUS_CODES:
        return "transient_provider_or_gateway"
    if status_code is not None and 400 <= status_code < 500:
        return "non_retryable_client_error"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, (ConnectionError, OSError)):
        return "connection_failure"
    return "unknown_failure"


async def run_with_bounded_retries(
    operation: Callable[[], Awaitable[T]],
    *,
    max_retries: int = 2,
    retryable: Callable[[BaseException], bool] | None = None,
    backoff_seconds: float = 0.0,
) -> T:
    """Retry transient failures a finite number of times, never client errors."""
    if not 0 <= max_retries <= 5:
        raise ValueError("max_retries must be between 0 and 5.")
    if backoff_seconds < 0:
        raise ValueError("backoff_seconds cannot be negative.")
    should_retry = retryable or (lambda error: is_transient_failure(error))
    for attempt in range(max_retries + 1):
        try:
            return await operation()
        except Exception as exc:
            if attempt >= max_retries or not should_retry(exc):
                raise
            if backoff_seconds:
                await asyncio.sleep(backoff_seconds * (2 ** attempt))
    raise RuntimeError("Unreachable retry state.")
