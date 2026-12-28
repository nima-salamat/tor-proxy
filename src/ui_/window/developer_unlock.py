"""Monotonic eight-click sequence for the hidden developer page."""
from __future__ import annotations

import time


class DeveloperUnlockSequence:
    """Unlock after eight consecutive quick clicks; reset after a long pause."""

    def __init__(self, required_clicks: int = 8, max_interval_seconds: float = 2.0):
        self.required_clicks = max(1, int(required_clicks))
        self.max_interval_seconds = max(0.1, float(max_interval_seconds))
        self._click_count = 0
        self._last_click_at: float | None = None

    @property
    def click_count(self) -> int:
        return self._click_count

    def reset(self) -> None:
        self._click_count = 0
        self._last_click_at = None

    def register_click(self, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else float(now)
        if (
            self._last_click_at is None
            or current < self._last_click_at
            or current - self._last_click_at > self.max_interval_seconds
        ):
            self._click_count = 0
        self._click_count += 1
        self._last_click_at = current
        if self._click_count >= self.required_clicks:
            self.reset()
            return True
        return False
