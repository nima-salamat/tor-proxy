"""Lazy, bounded Event Log widget facade for the Home page.

The drawer is optional UI: keep its QTextEdit and icon-heavy module out of the
first Home frame, while retaining a bounded record of events emitted earlier.
This module deliberately has no Qt imports so importing it is inexpensive.
"""

from __future__ import annotations

from collections import deque
from typing import Callable, Any


class LazyLogWindow:
    """Materialize the real Event Log only when a caller first needs its UI."""

    def __init__(
        self,
        *,
        layout: Any,
        widget_factory: Callable[[], Any],
        max_pending_messages: int = 2000,
    ) -> None:
        self._layout = layout
        self._widget_factory = widget_factory
        self._max_pending_messages = max(1, int(max_pending_messages))
        self._widget = None
        self._pending: deque[tuple[str, Any]] = deque()
        self._dropped_messages = 0

    @property
    def is_materialized(self) -> bool:
        """Whether the underlying QWidget has been constructed."""
        return self._widget is not None

    @property
    def pending_count(self) -> int:
        """Number of early log entries waiting for the first drawer open."""
        return len(self._pending)

    @property
    def dropped_messages(self) -> int:
        """Number of oldest entries discarded to keep the startup queue bounded."""
        return self._dropped_messages

    def update_log(self, message: object, level: Any = None) -> None:
        """Buffer an early event or forward it to the already-visible log model."""
        text = str(message)
        widget = self._widget
        if widget is not None:
            widget.update_log(text, level=level)
            return

        if len(self._pending) >= self._max_pending_messages:
            self._pending.popleft()
            self._dropped_messages += 1
        self._pending.append((text, level))

    def ensure_widget(self):
        """Create, insert and prime the real drawer once, then return it."""
        if self._widget is not None:
            return self._widget

        widget = self._widget_factory()
        if widget is None:
            raise RuntimeError("The Event Log widget factory returned None.")

        try:
            self._layout.insertWidget(0, widget, 0)
            if self._dropped_messages:
                widget.update_log(
                    (
                        f"{self._dropped_messages} earlier Event Log messages "
                        "were omitted because the startup buffer reached its limit."
                    ),
                    level="warning",
                )
            for message, level in self._pending:
                widget.update_log(message, level=level)
        except Exception:
            self._layout.removeWidget(widget)
            delete_later = getattr(widget, "deleteLater", None)
            if callable(delete_later):
                delete_later()
            raise

        self._widget = widget
        self._pending.clear()
        self._dropped_messages = 0
        return widget

    def __getattr__(self, name: str):
        """Delegate QWidget APIs lazily for existing Home integrations."""
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.ensure_widget(), name)
