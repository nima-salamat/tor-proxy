from __future__ import annotations

import pytest

from torproxy.transport_recovery import AdaptiveRetryPolicy, classify_backend_failure


def test_single_backend_gets_the_full_remaining_connect_budget():
    policy = AdaptiveRetryPolicy()
    assert policy.attempt_timeout(91.0, 1, (100.0,)) == 91.0


def test_cold_start_attempt_is_bounded_by_fair_share_and_default_cap():
    policy = AdaptiveRetryPolicy()
    assert policy.attempt_timeout(120.0, 4) == 30.0
    assert policy.attempt_timeout(40.0, 2) == 20.0


def test_successful_connect_p95_expands_or_reduces_attempt_window():
    policy = AdaptiveRetryPolicy()
    assert policy.attempt_timeout(120.0, 2, (10_000, 20_000, 30_000, 40_000)) == 45.0
    assert policy.attempt_timeout(120.0, 2, (500, 600, 700, 800)) == 8.0


def test_attempt_budget_never_exceeds_remaining_global_deadline():
    policy = AdaptiveRetryPolicy()
    assert policy.attempt_timeout(3.0, 4) == 0.75
    assert policy.attempt_timeout(0.0, 2) == 0.0
    assert policy.attempt_timeout(0.01, 2) == 0.01


@pytest.mark.parametrize(
    ("stage", "error", "expected"),
    [
        ("tcp_connect", OSError("refused"), "backend_tcp_connect"),
        ("tcp_connect", TimeoutError("timed out"), "backend_tcp_connect_timeout"),
        ("socks_greeting", OSError("bad greeting"), "backend_socks_handshake"),
        ("socks_greeting", TimeoutError("timed out"), "backend_socks_handshake_timeout"),
        ("destination_connect", TimeoutError("slow stream"), "backend_connect_timeout"),
        ("destination_connect", OSError("reset"), "backend_connect_io"),
    ],
)
def test_backend_failure_classification_uses_the_failure_phase(stage, error, expected):
    assert classify_backend_failure(stage, error) == expected


def test_retry_policy_rejects_invalid_limits():
    with pytest.raises(ValueError, match="min_attempt_timeout"):
        AdaptiveRetryPolicy(min_attempt_timeout=50, max_attempt_timeout=20)
    with pytest.raises(ValueError, match="finite positive"):
        AdaptiveRetryPolicy(cold_start_timeout=0)