"""Adaptive retry budgeting and backend-failure classification for Main Tor."""

from __future__ import annotations

import math
from collections.abc import Iterable


class AdaptiveRetryPolicy:
    """Allocate one CONNECT deadline fairly across candidate Tor workers.

    A single available worker receives the complete remaining deadline. With
    multiple workers, each attempt is bounded by both a fair share of the
    remaining budget and a latency-informed target. Successful CONNECT samples
    are used because local TCP-connect time and destination refusals are not
    useful predictors of Tor stream-attachment latency.
    """

    def __init__(
        self,
        *,
        cold_start_timeout: float = 30.0,
        min_attempt_timeout: float = 8.0,
        max_attempt_timeout: float = 45.0,
        latency_multiplier: float = 2.0,
    ) -> None:
        values = (cold_start_timeout, min_attempt_timeout, max_attempt_timeout, latency_multiplier)
        if any(not math.isfinite(float(value)) or float(value) <= 0 for value in values):
            raise ValueError("Retry policy values must be finite positive numbers.")
        if min_attempt_timeout > max_attempt_timeout:
            raise ValueError("min_attempt_timeout cannot exceed max_attempt_timeout.")
        self.cold_start_timeout = float(cold_start_timeout)
        self.min_attempt_timeout = float(min_attempt_timeout)
        self.max_attempt_timeout = float(max_attempt_timeout)
        self.latency_multiplier = float(latency_multiplier)

    @staticmethod
    def _p95(values: list[float]) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        index = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * 0.95) - 1))
        return ordered[index]

    def attempt_timeout(
        self,
        remaining_seconds: float,
        remaining_attempts: int,
        latency_samples_ms: Iterable[float] = (),
    ) -> float:
        """Return this attempt seconds without extending the request deadline."""
        remaining = max(0.0, float(remaining_seconds))
        if remaining_attempts < 1:
            raise ValueError("remaining_attempts must be at least one.")
        if remaining <= 0.0:
            return 0.0
        if remaining_attempts == 1:
            return remaining

        samples: list[float] = []
        for sample in latency_samples_ms:
            try:
                value = float(sample)
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(value) and value > 0:
                samples.append(value)

        p95_ms = self._p95(samples)
        target = (
            p95_ms * self.latency_multiplier / 1000.0
            if p95_ms is not None
            else self.cold_start_timeout
        )
        target = max(self.min_attempt_timeout, min(self.max_attempt_timeout, target))
        fair_share = remaining / remaining_attempts
        return min(remaining, max(0.05, min(fair_share, target)))


def classify_backend_failure(stage: str, error: BaseException) -> str:
    """Classify a failed attempt without confusing destination errors with worker faults."""
    timed_out = isinstance(error, TimeoutError)
    if stage == "tcp_connect":
        return "backend_tcp_connect_timeout" if timed_out else "backend_tcp_connect"
    if stage == "socks_greeting":
        return "backend_socks_handshake_timeout" if timed_out else "backend_socks_handshake"
    if stage == "destination_connect":
        return "backend_connect_timeout" if timed_out else "backend_connect_io"
    return "backend_unknown"
