from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture()
def qt_app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_every_seasonal_particle_is_a_valid_bundled_svg():
    from PySide6.QtSvg import QSvgRenderer

    from ui_.window.seasonal_effects import EVENT_PROFILES

    root = Path(__file__).resolve().parents[1]
    names = {
        asset
        for profile in EVENT_PROFILES.values()
        for asset in profile.assets
    }
    assert len(names) >= 8
    for name in names:
        path = root / "assets" / "seasonal" / name
        assert path.is_file(), f"Missing seasonal SVG: {name}"
        assert QSvgRenderer(str(path)).isValid(), f"Invalid seasonal SVG: {name}"


def test_each_event_selects_its_own_cross_page_effect_profile(qt_app):
    from PySide6.QtWidgets import QWidget

    from ui_.window.celebrations import EVENTS
    from ui_.window.seasonal_effects import EVENT_PROFILES, SeasonalEffectsOverlay

    parent = QWidget()
    parent.resize(960, 620)
    overlay = SeasonalEffectsOverlay(parent)
    try:
        for event in EVENTS:
            overlay.set_event(event)
            assert overlay.current_event_key == event.key
            assert overlay.particle_count > 0
            assert event.key in EVENT_PROFILES

        overlay.set_event(None)
        assert overlay.current_event_key is None
        assert overlay.particle_count == 0
        assert overlay.isHidden()
    finally:
        overlay.close()
        parent.close()
        overlay.deleteLater()
        parent.deleteLater()
