from __future__ import annotations

from ui_.window.lazy_log_window import LazyLogWindow


class FakeLayout:
    def __init__(self) -> None:
        self.widgets = []

    def insertWidget(self, index, widget, stretch=0) -> None:
        self.widgets.insert(index, widget)

    def removeWidget(self, widget) -> None:
        if widget in self.widgets:
            self.widgets.remove(widget)


class FakeLogWidget:
    def __init__(self) -> None:
        self.entries = []
        self.deleted = False

    def update_log(self, message, level=None) -> None:
        self.entries.append((message, level))

    def deleteLater(self) -> None:
        self.deleted = True


def test_event_log_is_not_constructed_until_a_widget_api_is_needed():
    layout = FakeLayout()
    created = []

    def factory():
        widget = FakeLogWidget()
        created.append(widget)
        return widget

    lazy_log = LazyLogWindow(layout=layout, widget_factory=factory)
    lazy_log.update_log("startup event", level="info")

    assert lazy_log.is_materialized is False
    assert lazy_log.pending_count == 1
    assert created == []
    assert layout.widgets == []

    widget = lazy_log.ensure_widget()

    assert lazy_log.is_materialized is True
    assert created == [widget]
    assert layout.widgets == [widget]
    assert widget.entries == [("startup event", "info")]
    assert lazy_log.pending_count == 0


def test_event_log_materializes_only_once_and_forwards_later_messages():
    layout = FakeLayout()
    created = []

    def factory():
        widget = FakeLogWidget()
        created.append(widget)
        return widget

    lazy_log = LazyLogWindow(layout=layout, widget_factory=factory)
    first = lazy_log.ensure_widget()
    second = lazy_log.ensure_widget()
    lazy_log.update_log("live event", level="warning")

    assert first is second
    assert created == [first]
    assert layout.widgets == [first]
    assert first.entries == [("live event", "warning")]


def test_event_log_bounds_early_messages_and_reports_dropped_count():
    layout = FakeLayout()
    widget = FakeLogWidget()
    lazy_log = LazyLogWindow(
        layout=layout,
        widget_factory=lambda: widget,
        max_pending_messages=2,
    )

    lazy_log.update_log("oldest")
    lazy_log.update_log("middle", level="info")
    lazy_log.update_log("newest", level="error")

    assert lazy_log.pending_count == 2
    assert lazy_log.dropped_messages == 1

    lazy_log.ensure_widget()

    assert widget.entries == [
        (
            "1 earlier Event Log messages were omitted because the startup buffer reached its limit.",
            "warning",
        ),
        ("middle", "info"),
        ("newest", "error"),
    ]
    assert lazy_log.pending_count == 0
    assert lazy_log.dropped_messages == 0


def test_event_log_keeps_buffer_when_widget_factory_fails():
    layout = FakeLayout()
    lazy_log = LazyLogWindow(
        layout=layout,
        widget_factory=lambda: (_ for _ in ()).throw(RuntimeError("factory failed")),
    )
    lazy_log.update_log("preserve me")

    try:
        lazy_log.ensure_widget()
    except RuntimeError as error:
        assert str(error) == "factory failed"
    else:
        raise AssertionError("Expected the widget factory failure to propagate.")

    assert lazy_log.is_materialized is False
    assert lazy_log.pending_count == 1
    assert layout.widgets == []
