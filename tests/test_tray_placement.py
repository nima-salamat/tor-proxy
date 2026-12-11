"""Screen-edge and visibility-state tests for the tray popup."""

import pytest
from PySide6.QtCore import QRect, QSize

from ui_.window.tray_placement import (
    tray_popup_position,
    tray_visibility_action_text,
)


AREA = QRect(0, 0, 1920, 1080)
MENU = QSize(286, 250)


@pytest.mark.parametrize(
    ("icon", "expected_direction"),
    [
        (QRect(940, 0, 24, 24), "below"),
        (QRect(940, 1056, 24, 24), "above"),
        (QRect(0, 500, 24, 24), "right"),
        (QRect(1896, 500, 24, 24), "left"),
    ],
)
def test_tray_menu_opens_inward_from_each_screen_edge(icon, expected_direction):
    position = tray_popup_position(icon, MENU, AREA)
    if expected_direction == "below":
        assert position.y() > icon.bottom()
    elif expected_direction == "above":
        assert position.y() + MENU.height() < icon.top()
    elif expected_direction == "right":
        assert position.x() > icon.right()
    else:
        assert position.x() + MENU.width() < icon.left()


def test_tray_menu_falls_back_to_the_roomiest_side_when_preferred_side_is_too_small():
    icon = QRect(940, 0, 24, 24)
    shallow_area = QRect(0, 0, 1920, 280)
    position = tray_popup_position(icon, MENU, shallow_area)

    assert position.y() >= shallow_area.top()
    assert position.y() + MENU.height() <= shallow_area.bottom() + 1


def test_tray_menu_is_clamped_inside_areas_with_nonzero_origin():
    area = QRect(1920, 80, 1200, 800)
    icon = QRect(3060, 80, 24, 24)
    position = tray_popup_position(icon, MENU, area)

    assert position.x() >= area.left()
    assert position.y() >= area.top()
    assert position.x() + MENU.width() <= area.right() + 1
    assert position.y() + MENU.height() <= area.bottom() + 1


@pytest.mark.parametrize(
    ("visible", "minimized", "expected"),
    [
        (True, False, "Hide window"),
        (False, False, "Show window"),
        (True, True, "Show window"),
        (False, True, "Show window"),
    ],
)
def test_tray_visibility_action_text_matches_the_actual_window_state(
    visible, minimized, expected
):
    assert tray_visibility_action_text(visible, minimized) == expected
