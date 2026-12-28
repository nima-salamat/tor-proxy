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



def test_each_celebration_uses_distinct_motion_and_expected_artwork():
    from ui_.window.seasonal_effects import EVENT_PROFILES

    christmas = EVENT_PROFILES["christmas"]
    yalda = EVENT_PROFILES["yalda-night"]
    nowruz = EVENT_PROFILES["nowruz"]

    assert "fall" in christmas.motion_types
    assert "twinkle" in christmas.motion_types
    assert {"sway", "float", "twinkle"}.issubset(yalda.motion_types)
    assert {"sway", "float", "twinkle", "fall"}.issubset(nowruz.motion_types)

    yalda_assets = set(yalda.assets)
    nowruz_assets = set(nowruz.assets)
    assert {
        "pomegranate.svg",
        "watermelon-slice.svg",
        "pomegranate-arils.svg",
        "pistachio.svg",
        "sunflower-seed.svg",
    }.issubset(yalda_assets)
    assert {"pistachio.svg", "sunflower-seed.svg"}.issubset(nowruz_assets)

    # Every traditional Haft-Seen item must have its own clear vector asset.
    assert {
        "sabzeh.svg",
        "samanu.svg",
        "senjed.svg",
        "garlic.svg",
        "apple.svg",
        "sumac.svg",
        "vinegar.svg",
    }.issubset(nowruz_assets)
    assert {"mirror.svg", "candle.svg", "goldfish.svg", "hyacinth.svg"}.issubset(
        nowruz_assets
    )
