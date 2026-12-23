"""Retry, timeout and circuit-breaker helpers for provider calls.

Providers fail in three ways that matter here: they are slow, they rate-limit,
or they go down. Retrying immediately makes the first two worse, so calls are
wrapped in bounded exponential backoff with jitter; a breaker stops us from
hammering a provider that is clearly unhealthy.

Each client is responsible for translating its SDK's exceptions into
:class:`TransientError`; this module stays provider-agnostic.
"""

from __future__ import annotations

import logging
import random
import time

from utils.config import settings

logger = logging.getLogger(__name__)


class TransientError(Exception):
    """A provider failure worth retrying: 429, 5xx, timeout, connection reset."""


class ProviderUnavailable(Exception):
    """The provider stayed unavailable after retries, or its breaker is open."""


class CircuitBreaker:
    """Counts consecutive failures and fails fast once a provider looks dead."""

    def __init__(self, *, threshold: int, cooldown_s: float):
        self._threshold = max(1, threshold)
        self._cooldown_s = max(0.0, cooldown_s)
        self._failures = 0
        self._opened_at: float | None = None

    def allow(self) -> bool:
        if self._opened_at is None:
            return True
        if time.monotonic() - self._opened_at >= self._cooldown_s:
            # Half-open: let exactly one probe through. Leaving the failure
            # count one short of the threshold means a single failed probe
            # re-opens the breaker instead of needing a full new run.
            self._opened_at = None
            self._failures = self._threshold - 1
            return True
        return False

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._threshold:
            self._opened_at = time.monotonic()
            logger.warning("Circuit opened after %d consecutive failures", self._failures)

    @property
    def is_open(self) -> bool:
        return self._opened_at is not None


def call_with_retry(fn, *, breaker: CircuitBreaker, label: str):
    """Runs ``fn`` with bounded retries and records the outcome on ``breaker``.

    Only :class:`TransientError` is retried; anything else (bad request, auth
    failure, programming error) propagates immediately — retrying those only
    wastes time and hides the real problem.
    """
    if not breaker.allow():
        raise ProviderUnavailable(f"{label}: circuit breaker is open")

    attempts = max(1, settings.llm_max_retries + 1)
    last_error: TransientError | None = None
    started = time.monotonic()

    for attempt in range(1, attempts + 1):
        try:
            result = fn()
        except TransientError as exc:
            last_error = exc
            if attempt == attempts:
                break
            delay = settings.llm_retry_base_delay_s * (2 ** (attempt - 1))
            delay += random.uniform(0, delay * 0.25)
            # Give up rather than start an attempt that could finish after
            # the app has stopped waiting.
            elapsed = time.monotonic() - started
            if elapsed + delay + settings.llm_timeout_s > settings.llm_total_budget_s:
                logger.warning(
                    "%s failed (attempt %d/%d): %s - no time left to retry",
                    label, attempt, attempts, exc,
                )
                break
            logger.warning(
                "%s failed (attempt %d/%d): %s - retrying in %.2fs",
                label, attempt, attempts, exc, delay,
            )
            time.sleep(delay)
        else:
            breaker.record_success()
            return result

    breaker.record_failure()
    raise ProviderUnavailable(f"{label}: {last_error}") from last_error
