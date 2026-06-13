"""Retry with full-jitter exponential backoff for provider API calls.

Transient API failures (rate limits, overload, timeouts) should never kill
an investigation. Retryability is decided by exception type or by a
``status_code`` attribute, so both the anthropic and openai SDKs are
covered without importing either here.
"""

from __future__ import annotations

import random
import time
from typing import Callable, TypeVar

T = TypeVar("T")

RETRYABLE_STATUS = frozenset({408, 409, 429, 500, 502, 503, 529})


def call_with_retries(
    fn: Callable[[], T],
    *,
    retryable: tuple[type[Exception], ...] = (),
    retryable_status: frozenset[int] = RETRYABLE_STATUS,
    max_attempts: int = 5,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    sleep: Callable[[float], None] = time.sleep,
    rng: Callable[[], float] = random.random,
) -> T:
    """Call `fn`, retrying transient failures with full-jitter backoff.

    `sleep` and `rng` are injectable so tests run deterministically and
    without waiting.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    for attempt in range(max_attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - filtered just below
            transient = isinstance(exc, retryable) or (
                getattr(exc, "status_code", None) in retryable_status
            )
            if not transient or attempt == max_attempts - 1:
                raise
            sleep(rng() * min(max_delay, base_delay * 2**attempt))
    raise AssertionError("unreachable")  # pragma: no cover
