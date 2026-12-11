"""Geometry helpers for placing tray popups toward the available screen area."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize


def tray_popup_position(
    anchor_rect: QRect,
    menu_size: QSize,
    available_geometry: QRect,
    *,
    gap: int = 8,
) -> QPoint:
    """Place a tray popup toward the nearest screen edge, then clamp it on-screen.

    Top panels open downward, bottom panels upward, and vertical side panels
    inward. If that side cannot fit the menu, the roomiest alternative is used.
    """
    area = QRect(available_geometry)
    anchor = QRect(anchor_rect)
    size = QSize(menu_size)
    if area.isEmpty():
        return QPoint(anchor.topLeft())

    if anchor.isEmpty():
        anchor = QRect(area.center(), QSize(1, 1))

    center = anchor.center()
    distances = {
        "top": center.y() - area.top(),
        "bottom": area.bottom() - center.y(),
        "left": center.x() - area.left(),
        "right": area.right() - center.x(),
    }
    nearest_edge = min(distances, key=distances.get)
    preferred_direction = {
        "top": "below",
        "bottom": "above",
        "left": "right",
        "right": "left",
    }[nearest_edge]

    available_space = {
        "below": area.bottom() - anchor.bottom() - gap + 1,
        "above": anchor.top() - area.top() - gap,
        "right": area.right() - anchor.right() - gap + 1,
        "left": anchor.left() - area.left() - gap,
    }
    required_space = {
        "below": size.height(),
        "above": size.height(),
        "right": size.width(),
        "left": size.width(),
    }

    if available_space[preferred_direction] >= required_space[preferred_direction]:
        direction = preferred_direction
    else:
        fitting = [
            candidate
            for candidate, space in available_space.items()
            if space >= required_space[candidate]
        ]
        if fitting:
            direction = max(fitting, key=available_space.get)
        else:
            direction = max(available_space, key=available_space.get)

    if direction in {"below", "above"}:
        x = center.x() - size.width() // 2
        y = (
            anchor.bottom() + gap + 1
            if direction == "below"
            else anchor.top() - size.height() - gap
        )
    else:
        x = (
            anchor.right() + gap + 1
            if direction == "right"
            else anchor.left() - size.width() - gap
        )
        y = center.y() - size.height() // 2

    max_x = area.right() - size.width() + 1
    max_y = area.bottom() - size.height() + 1
    x = area.left() if max_x < area.left() else min(max(x, area.left()), max_x)
    y = area.top() if max_y < area.top() else min(max(y, area.top()), max_y)
    return QPoint(x, y)


def tray_visibility_action_text(window_visible: bool, minimized: bool) -> str:
    """Return the command the tray should offer for the current window state."""
    return "Hide window" if bool(window_visible) and not bool(minimized) else "Show window"



def tray_visibility_action_text(window_visible: bool, minimized: bool) -> str:
    """Return the command the tray should offer for the current window state."""
    return "Hide window" if bool(window_visible) and not bool(minimized) else "Show window"
