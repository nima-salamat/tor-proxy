"""Prevent accidental QComboBox value changes from mouse-wheel scrolling."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QAbstractScrollArea, QComboBox, QWidget


class ComboBoxWheelGuard(QObject):
    """Keep wheel gestures on a closed combo box from changing its selection.

    When the combo belongs to a scroll area, forward the wheel gesture to that
    area's viewport so the page can still scroll normally.
    """

    @staticmethod
    def _find_combo_box(widget: QWidget) -> QComboBox | None:
        current: QWidget | None = widget
        while current is not None:
            if isinstance(current, QComboBox):
                return current
            current = current.parentWidget()
        return None

    @staticmethod
    def _forward_to_scroll_area(widget: QWidget, event: QWheelEvent) -> bool:
        current = widget.parentWidget()
        while current is not None:
            if isinstance(current, QAbstractScrollArea):
                viewport = current.viewport()
                global_position = widget.mapToGlobal(event.position().toPoint())
                local_position = viewport.mapFromGlobal(global_position)
                forwarded = QWheelEvent(
                    QPointF(local_position),
                    QPointF(global_position),
                    event.pixelDelta(),
                    event.angleDelta(),
                    event.buttons(),
                    event.modifiers(),
                    event.phase(),
                    event.inverted(),
                    event.source(),
                )
                QApplication.sendEvent(viewport, forwarded)
                return True
            current = current.parentWidget()
        return False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt virtual
        if event.type() != QEvent.Type.Wheel or not isinstance(watched, QWidget):
            return False
        if not isinstance(event, QWheelEvent):
            return False

        combo = self._find_combo_box(watched)
        if combo is None:
            return False

        try:
            if combo.view().isVisible():
                # Keep normal wheel navigation inside an open drop-down list.
                return False
        except RuntimeError:
            return False

        # Do not let a wheel gesture over a closed combo box select another item.
        self._forward_to_scroll_area(watched, event)
        return True


def install_combo_box_wheel_guard(app: QApplication) -> ComboBoxWheelGuard:
    """Install one application-wide guard for existing and future combo boxes."""
    guard = getattr(app, "_torproxy_combo_box_wheel_guard", None)
    if isinstance(guard, ComboBoxWheelGuard):
        return guard
    guard = ComboBoxWheelGuard(app)
    app.installEventFilter(guard)
    setattr(app, "_torproxy_combo_box_wheel_guard", guard)
    return guard
