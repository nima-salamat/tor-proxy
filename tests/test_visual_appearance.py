"""Offline regressions for the desktop appearance; no services are started."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_visual_theme_preference_round_trips_independently_of_light_dark_mode(tmp_path):
    from config import Config, ConfigError, DEFAULT_DATA
    from ui_.window.design import VISUAL_THEMES

    config = Config()
    config.path = tmp_path / "appearance.json"
    config.load()
    assert config["visual_theme"] == "violet"
    for key in VISUAL_THEMES:
        config.update_many({"mode": "light", "theme_preference": "system", "visual_theme": key})
        reloaded = config.load()
        assert (reloaded["theme_preference"], reloaded["mode"], reloaded["visual_theme"]) == (
            "system", "light", key,
        )
    with pytest.raises(ConfigError, match="visual theme"):
        Config._validate({**DEFAULT_DATA, "visual_theme": "unknown"})


def test_application_stylesheet_cache_is_keyed_by_visual_theme(monkeypatch):
    import ui

    current_theme = ["violet"]
    monkeypatch.setattr(ui, "visual_theme_key", lambda: current_theme[0])
    monkeypatch.setattr(ui, "desktop_stylesheet", lambda mode: f"{mode}:{current_theme[0]}")
    ui._THEME_STYLESHEET_CACHE.clear()

    violet = ui._theme_stylesheet("dark")
    current_theme[0] = "ember"
    ember = ui._theme_stylesheet("dark")

    assert violet == "dark:violet"
    assert ember == "dark:ember"
    assert violet != ember


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_settings_checkbox_indicator_uses_the_active_visual_theme(qt_app, mode, visual_theme):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage
    from ui_.window.design import desktop_palette
    from ui_.widgets.theme_checkbox import ThemeAwareCheckBox

    tokens = desktop_palette(mode, visual_theme)
    checkbox = ThemeAwareCheckBox("Enable option")
    checkbox.set_theme_palette(tokens)
    checkbox.setStyleSheet(
        "QCheckBox { background: transparent; spacing: 7px; } "
        "QCheckBox::indicator { width: 16px; height: 16px; margin-left: 1px; }"
    )
    checkbox.resize(180, 32)
    checkbox.show()
    qt_app.processEvents()
    indicator = checkbox._indicator_rect()
    assert indicator.isValid()

    def center_color():
        image = QImage(
            checkbox.size(), QImage.Format.Format_ARGB32_Premultiplied
        )
        image.fill(Qt.GlobalColor.transparent)
        checkbox.render(image)
        return image.pixelColor(indicator.center())

    checkbox.setChecked(False)
    qt_app.processEvents()
    assert center_color() == QColor(tokens.field)

    checkbox.setChecked(True)
    qt_app.processEvents()
    assert center_color() == QColor(tokens.primary)

    checkbox.set_theme_palette(desktop_palette(mode, "ember" if visual_theme != "ember" else "lagoon"))
    qt_app.processEvents()
    changed_tokens = checkbox._theme_palette
    assert center_color() == QColor(changed_tokens.primary)
    checkbox.close()


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_keyboard_focus_and_page_selection_are_independent_of_mouse_actions(qt_app, mode):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QButtonGroup, QPushButton, QStyle, QVBoxLayout, QWidget
    from ui_.window.button_focus import has_keyboard_focus, install_button_focus_policy
    from ui_.window.design import desktop_stylesheet

    install_button_focus_policy(qt_app)
    panel = QWidget()
    panel.setStyleSheet(desktop_stylesheet(mode, "lagoon"))
    layout = QVBoxLayout(panel)
    action = QPushButton("Action")
    action.setIcon(panel.style().standardIcon(QStyle.StandardPixmap.SP_DialogApplyButton))
    layout.addWidget(action)
    group = QButtonGroup(panel)
    home, settings = QPushButton("Home"), QPushButton("Settings")
    for button in (home, settings):
        button.setCheckable(True)
        group.addButton(button)
        layout.addWidget(button)
    home.setChecked(True)
    clicks = []
    action.clicked.connect(lambda: clicks.append(True))
    panel.show()
    panel.activateWindow()
    qt_app.processEvents()
    try:
        settings.setFocus(Qt.FocusReason.TabFocusReason)
        QTest.mouseMove(panel, panel.rect().bottomRight())
        qt_app.processEvents()
        idle_action = action.grab().toImage()

        QTest.mouseClick(action, Qt.MouseButton.LeftButton)
        QTest.mouseMove(panel, panel.rect().bottomRight())
        qt_app.processEvents()
        assert clicks == [True]
        assert not has_keyboard_focus(action)
        assert action.grab().toImage() == idle_action
        assert home.isChecked() and not settings.isChecked()

        QTest.mouseClick(settings, Qt.MouseButton.LeftButton)
        assert not home.isChecked() and settings.isChecked()
        assert not has_keyboard_focus(settings)

        action.setFocus(Qt.FocusReason.TabFocusReason)
        assert has_keyboard_focus(action)
        assert action._keyboard_focus_ring.isVisible()
        assert action.grab().toImage() != idle_action
        QTest.keyClick(action, Qt.Key.Key_Space)
        assert clicks == [True, True]
        assert not home.isChecked() and settings.isChecked()
        QTest.mouseClick(action, Qt.MouseButton.LeftButton)
        assert not action._keyboard_focus_ring.isVisible()
    finally:
        panel.close()
        panel.deleteLater()


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_keyboard_focus_ring_uses_the_active_visual_theme(qt_app, monkeypatch, mode, visual_theme):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QPushButton
    import ui_.window.button_focus as focus_module
    import ui_.window.design as design_module
    from ui_.window.design import desktop_palette

    monkeypatch.setattr(focus_module, "CONFIG", {"mode": mode})
    monkeypatch.setattr(design_module, "visual_theme_key", lambda: visual_theme)
    button = QPushButton("Keyboard action")
    button.resize(180, 42)
    button.show()
    ring = focus_module._ButtonFocusRing(button)
    ring.setGeometry(button.rect())
    ring.show()
    qt_app.processEvents()

    try:
        image = ring.grab().toImage()
        expected = QColor(desktop_palette(mode, visual_theme).accent)
        pixels = [
            image.pixelColor(x, y)
            for y in range(image.height())
            for x in range(image.width())
        ]
        assert expected in pixels
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_reenabled_action_does_not_steal_focus_from_the_users_current_editor(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLineEdit, QPushButton, QVBoxLayout, QWidget
    from ui_.window.button_focus import has_keyboard_focus, install_button_focus_policy

    install_button_focus_policy(qt_app)
    panel = QWidget()
    layout = QVBoxLayout(panel)
    action = QPushButton("Connect", panel)
    editor = QLineEdit(panel)
    layout.addWidget(action)
    layout.addWidget(editor)
    panel.show()
    panel.activateWindow()
    qt_app.processEvents()

    try:
        action.setFocus(Qt.FocusReason.TabFocusReason)
        qt_app.processEvents()
        assert has_keyboard_focus(action)

        # A long-running action disables its initiating control. The user may
        # continue elsewhere while it runs; completion must not steal focus.
        action.setEnabled(False)
        editor.setFocus(Qt.FocusReason.OtherFocusReason)
        qt_app.processEvents()
        assert editor.hasFocus()

        action.setEnabled(True)
        qt_app.processEvents()
        assert editor.hasFocus()
        assert not has_keyboard_focus(action)
    finally:
        panel.close()
        panel.deleteLater()
        qt_app.processEvents()


def test_modifier_only_keypress_does_not_show_a_separate_focus_ring(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget
    from ui import GlassNavigationButton
    from ui_.window.button_focus import has_keyboard_focus, install_button_focus_policy

    install_button_focus_policy(qt_app)
    panel = QWidget()
    layout = QVBoxLayout(panel)
    ordinary = QPushButton("Action", panel)
    navigation = GlassNavigationButton("Home", panel)
    layout.addWidget(ordinary)
    layout.addWidget(navigation)
    panel.show()
    panel.activateWindow()
    qt_app.processEvents()

    try:
        # A Ctrl-only press must not turn mouse focus into keyboard focus.
        ordinary.setFocus(Qt.FocusReason.MouseFocusReason)
        qt_app.processEvents()
        assert ordinary.hasFocus()
        assert not has_keyboard_focus(ordinary)
        QTest.keyPress(ordinary, Qt.Key.Key_Control)
        qt_app.processEvents()
        assert not has_keyboard_focus(ordinary)
        assert not getattr(ordinary, "_keyboard_focus_ring", None)
        QTest.keyRelease(ordinary, Qt.Key.Key_Control)

        # A real key still enables the ordinary control's keyboard cue.
        QTest.keyPress(ordinary, Qt.Key.Key_A)
        qt_app.processEvents()
        assert has_keyboard_focus(ordinary)
        assert ordinary._keyboard_focus_ring.isVisible()
        QTest.keyRelease(ordinary, Qt.Key.Key_A)

        # Glass navigation controls own their capsule focus rendering; the
        # global rectangular overlay must never be attached to them.
        assert navigation.property("buttonOwnsFocusRing") is True
        navigation.setFocus(Qt.FocusReason.TabFocusReason)
        qt_app.processEvents()
        assert has_keyboard_focus(navigation)
        assert navigation._keyboard_focus is True
        assert not getattr(navigation, "_keyboard_focus_ring", None)
    finally:
        panel.close()
        panel.deleteLater()
        qt_app.processEvents()


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_connection_button_renders_four_distinct_motions_and_respects_reduced_motion(
    qt_app, monkeypatch, mode,
):
    from PySide6.QtCore import QAbstractAnimation
    from ui_.btn import pulse_button
    from ui_.window.design import VISUAL_THEMES, desktop_palette

    monkeypatch.setattr(pulse_button, "system_animations_enabled", lambda: True)
    clock = [1000.0]
    monkeypatch.setattr(pulse_button.time, "monotonic", lambda: clock[0])
    # PulseButton paints from monotonic time directly, rather than from Qt's
    # QPropertyAnimation frame clock. Freeze and advance that clock explicitly
    # so this rendering test is deterministic on fast and slow CI workers.
    # Hold colors constant so different pixels prove the animation shapes differ.
    palette = desktop_palette(mode, "violet")
    monkeypatch.setattr(pulse_button, "desktop_palette", lambda *_: palette)
    button = pulse_button.PulseButton()
    button.show()
    frames = []
    durations = set()
    try:
        for key, theme in VISUAL_THEMES.items():
            monkeypatch.setattr(pulse_button, "visual_theme_key", lambda: key)
            button.set_appearance(mode)
            button.set_connected(False)
            idle_duration = button.outer_anim.duration()
            button.set_connecting()  # Presentation only; no clicked signal or service.
            assert button.motion == theme.motion
            assert button.state == "connecting"
            assert button.outer_anim.state() == QAbstractAnimation.State.Running
            duration = button.outer_anim.duration()
            assert duration < idle_duration
            durations.add(duration)
            button.outer_anim.pause()
            if button.halo_anim.state() == QAbstractAnimation.State.Running:
                button.halo_anim.pause()
            period_ms = (
                button._STATE_TIMING[button.state][0]
                * button._MOTION_TEMPO[button.motion]
            )
            clock[0] += period_ms * 0.25 / 1000.0
            button.update()
            first = button.grab().toImage()
            clock[0] += period_ms * 0.25 / 1000.0
            button.update()
            assert first != button.grab().toImage()
            assert all(first != frame for frame in frames)
            frames.append(first)
        assert len(durations) == len(VISUAL_THEMES)

        button.set_connected(True)
        assert button.state == "connected"
        success_duration = button.outer_anim.duration()
        button._finish_connected_feedback()
        assert button.state == "disconnect"
        assert button.outer_anim.duration() > success_duration

        monkeypatch.setattr(pulse_button, "system_animations_enabled", lambda: False)
        button.set_appearance(mode)
        assert button.outer_anim.state() == QAbstractAnimation.State.Stopped
        assert button.halo_anim.state() == QAbstractAnimation.State.Stopped
        still = button.grab().toImage()
        button.outer_anim.setCurrentTime(100)
        assert button.grab().toImage() == still
        button.hide()
        assert button.outer_anim.state() == QAbstractAnimation.State.Stopped
    finally:
        button.close()
        button.deleteLater()


def test_connect_animation_runs_while_button_is_disabled_during_startup(
    qt_app, monkeypatch,
):
    from PySide6.QtCore import QAbstractAnimation
    from ui_.btn import pulse_button

    monkeypatch.setattr(pulse_button, "system_animations_enabled", lambda: True)
    monkeypatch.setattr(pulse_button, "visual_theme_key", lambda: "violet")
    clock = [1000.0]
    monkeypatch.setattr(pulse_button.time, "monotonic", lambda: clock[0])

    button = pulse_button.PulseButton()
    button.setEnabled(False)  # Core preparation keeps Connect non-interactive.
    button.show()
    qt_app.processEvents()
    try:
        assert not button.isEnabled()
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        assert button.halo_anim.state() == QAbstractAnimation.State.Running

        first_frame = button.grab().toImage()
        first_radius = button._pulse_radius
        clock[0] += 550.0 / 1000.0
        button.update()
        qt_app.processEvents()
        second_frame = button.grab().toImage()

        assert second_frame != first_frame
        assert button._pulse_radius != first_radius
        assert not button.isEnabled()

        # The same rule must keep the live connecting animation running when
        # Connect is disabled to prevent duplicate connection requests.
        button.set_connecting()
        button.setEnabled(False)
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        current_time = button.outer_anim.currentTime()
        from PySide6.QtTest import QTest
        QTest.qWait(55)
        qt_app.processEvents()
        assert button.outer_anim.currentTime() > current_time
        assert not button.isEnabled()

        button.hide()
        assert button.outer_anim.state() == QAbstractAnimation.State.Stopped
        assert button.halo_anim.state() == QAbstractAnimation.State.Stopped
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_lagoon_orbit_has_uniform_angular_speed_across_the_first_revolution():
    from math import hypot
    from PySide6.QtCore import QPointF
    from ui_.btn.pulse_button import PulseButton

    center = QPointF(120.0, 120.0)
    radius = 102.0
    steps = 256
    points = [
        PulseButton._orbit_point(center, radius, index / steps)
        for index in range(steps + 1)
    ]
    segment_lengths = [
        hypot(
            points[index + 1].x() - points[index].x(),
            points[index + 1].y() - points[index].y(),
        )
        for index in range(steps)
    ]

    # Equal elapsed-time intervals must cover equal angular distances,
    # including the intervals around all four former curve segment joins.
    assert max(segment_lengths) - min(segment_lengths) < 1e-8
    assert hypot(
        points[0].x() - points[-1].x(),
        points[0].y() - points[-1].y(),
    ) < 1e-9

    # The orbit helper must also preserve the requested radius at every phase.
    for point in points[::16]:
        assert abs(hypot(point.x() - center.x(), point.y() - center.y()) - radius) < 1e-9


def test_lagoon_orbit_rendering_does_not_use_segmented_curve_percentages():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1] / "src" / "ui_" / "btn" / "pulse_button.py"
    ).read_text(encoding="utf-8")
    assert "pointAtPercent" not in source
    assert "self._orbit_point(center, orbit_radius, phase)" in source


def test_connect_animation_keeps_running_and_keeps_its_phase_on_theme_change(
    qt_app, monkeypatch,
):
    from PySide6.QtCore import QAbstractAnimation
    from PySide6.QtTest import QTest
    from ui_.btn import pulse_button

    monkeypatch.setattr(pulse_button, "system_animations_enabled", lambda: True)
    monkeypatch.setattr(pulse_button, "visual_theme_key", lambda: "violet")
    button = pulse_button.PulseButton()
    button.show()
    qt_app.processEvents()
    try:
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        assert button.halo_anim.state() == QAbstractAnimation.State.Running

        pulse_phase = button._pulse_phase_started_at
        halo_phase = button._halo_phase_started_at
        outer_time = button.outer_anim.currentTime()
        halo_time = button.halo_anim.currentTime()

        button.set_appearance("light")
        assert button._pulse_phase_started_at == pulse_phase
        assert button._halo_phase_started_at == halo_phase
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        assert button.halo_anim.state() == QAbstractAnimation.State.Running

        QTest.qWait(50)
        qt_app.processEvents()
        assert button.outer_anim.currentTime() > outer_time
        assert button.halo_anim.currentTime() > halo_time
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_connect_button_uses_original_icons_with_circular_clipping(qt_app):
    from pathlib import Path
    from ui_.btn.pulse_button import PulseButton

    button = PulseButton()
    try:
        assert not button._source_idle_circle_pixmap.isNull()
        assert not button._source_connected_circle_pixmap.isNull()
        assert not button._idle_circle_pixmap.isNull()
        assert not button._connected_circle_pixmap.isNull()
        assert button._idle_circle_backdrop_color.isValid()
        assert button._connected_circle_backdrop_color.isValid()
        assert button._idle_circle_backdrop_color.alpha() == 255
        assert button._connected_circle_backdrop_color.alpha() == 255

        button.set_connected(False)
        idle_art = button._active_circle_background()
        assert idle_art.cacheKey() == button._idle_circle_pixmap.cacheKey()

        button.set_connected(True)
        connected_art = button._active_circle_background()
        assert connected_art.cacheKey() == button._connected_circle_pixmap.cacheKey()
        assert connected_art.cacheKey() != idle_art.cacheKey()

        button.set_disconnecting()
        assert button._active_circle_background().cacheKey() == connected_art.cacheKey()

        button.set_connected(False)
        assert button._active_circle_background().cacheKey() == idle_art.cacheKey()

        repository = Path(__file__).resolve().parents[1]
        spec = (repository / "packaging/torproxy.spec").read_text(encoding="utf-8")
        assert 'ROOT / "assets" / "icon.png"' in spec
        assert 'ROOT / "assets" / "icon-connected.png"' in spec
        assert 'icon-circle.png' not in spec
        assert 'icon-connected-circle.png' not in spec

        pulse_source = (
            repository / "src" / "ui_" / "btn" / "pulse_button.py"
        ).read_text(encoding="utf-8")
        assert 'resource_path("assets/icon.png")' in pulse_source
        assert 'resource_path("assets/icon-connected.png")' in pulse_source
        assert "circle_clip.addEllipse(shape_rect)" in pulse_source
        assert "self._active_circle_backdrop_color()" in pulse_source
        assert "painter.drawEllipse(shape_rect)" in pulse_source
        assert not (repository / "assets" / "icon-circle.png").exists()
        assert not (repository / "assets" / "icon-connected-circle.png").exists()
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_connect_button_image_preference_defaults_off_and_switches_artwork(qt_app, monkeypatch):
    from ui_.btn import pulse_button

    monkeypatch.setattr(pulse_button, "CONFIG", {
        "mode": "dark",
        "connect_button_show_image": False,
    })
    monkeypatch.setattr(pulse_button, "system_animations_enabled", lambda: False)

    button = pulse_button.PulseButton()
    button.show()
    qt_app.processEvents()
    try:
        assert button.image_enabled is False
        without_image = button.grab().toImage()

        button.set_image_enabled(True)
        assert button.image_enabled is True
        with_connect_image = button.grab().toImage()
        assert with_connect_image != without_image

        button.set_disconnect_available()
        with_disconnect_image = button.grab().toImage()
        assert with_disconnect_image != without_image

        button.set_image_enabled(False)
        assert button.image_enabled is False
        without_disconnect_image = button.grab().toImage()
        assert without_disconnect_image != with_disconnect_image
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_connect_label_style_is_separate_for_image_and_no_image_modes(qt_app, monkeypatch):
    from ui_.btn import pulse_button

    monkeypatch.setattr(pulse_button, "CONFIG", {
        "mode": "dark",
        "connect_button_show_image": False,
    })
    monkeypatch.setattr(pulse_button, "system_animations_enabled", lambda: False)

    button = pulse_button.PulseButton()
    button.show()
    qt_app.processEvents()
    backplates = []
    button._paint_label_backplate = lambda *args: backplates.append(args)
    try:
        # Without artwork all four labels keep the original text-only styling.
        for set_state in (
            lambda: button.set_connected(False),
            button.set_connecting,
            button.set_disconnect_available,
            button.set_disconnecting,
        ):
            set_state()
            button.grab()
        assert backplates == []

        # Enabling artwork switches to the dedicated high-contrast style.
        button.set_image_enabled(True)
        for set_state in (
            lambda: button.set_connected(False),
            button.set_connecting,
            button.set_disconnect_available,
            button.set_disconnecting,
        ):
            set_state()
            button.grab()
        assert len(backplates) == 4

        # Turning artwork off immediately restores the original text-only style.
        button.set_image_enabled(False)
        button.set_connected(False)
        button.grab()
        assert len(backplates) == 4
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_connect_button_labels_have_a_centered_high_contrast_backplate(qt_app):
    from PySide6.QtGui import QColor
    from ui_.btn.pulse_button import PulseButton

    button = PulseButton()
    try:
        for state_setter, expected_label in (
            (lambda: button.set_connected(False), "CONNECT"),
            (button.set_connecting, "CONNECTING"),
            (button.set_disconnecting, "DISCONNECTING…"),
            (button.set_disconnect_available, "DISCONNECT"),
        ):
            state_setter()
            button.setEnabled(False)
            width = button.fontMetrics().horizontalAdvance(expected_label)
            height = button.fontMetrics().height()
            rect = button._label_backplate_rect(width, height, 1.0)

            assert rect.center().x() == pytest.approx(button.width() / 2)
            assert rect.center().y() == pytest.approx(button.height() / 2)
            assert rect.width() >= width
            assert rect.height() > height
            assert button._label_text_color() == QColor("#ffffff")

        # The backplate is dark and partially transparent, with a light edge.
        button.set_appearance("dark")
        button.set_connected(False)
        button.setEnabled(True)
        rect = button._label_backplate_rect(
            button.fontMetrics().horizontalAdvance("CONNECT"),
            button.fontMetrics().height(),
            1.0,
        )
        assert rect.width() < button.width()
        assert rect.height() < button.height()
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_disconnect_labels_remain_white_when_the_button_is_disabled(qt_app):
    from PySide6.QtGui import QColor
    from ui_.btn.pulse_button import PulseButton

    button = PulseButton()
    try:
        # Disconnecting is disabled to prevent duplicate clicks, but its red
        # status face still needs a high-contrast white label.
        button.set_disconnecting()
        button.setEnabled(False)
        assert button._label_text_color() == QColor("#ffffff")

        # A retryable Disconnect action uses the same red face and white label.
        button.set_disconnect_available()
        assert button._label_text_color() == QColor("#ffffff")

        # Other disabled states retain the subdued disabled-label treatment.
        button.set_connecting()
        button.setEnabled(False)
        assert button._label_text_color() == QColor(button._palette.disabled)
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_connect_artwork_uses_low_opacity_active_theme_wash(qt_app, monkeypatch, mode):
    from PySide6.QtGui import QColor
    from ui_.btn import pulse_button
    from ui_.window.design import VISUAL_THEMES

    button = pulse_button.PulseButton()
    try:
        overlay_colors = set()
        for theme in VISUAL_THEMES:
            monkeypatch.setattr(
                pulse_button, "visual_theme_key", lambda selected=theme: selected
            )
            button.set_appearance(mode)

            overlay = button._theme_overlay_color()
            expected = QColor(button._palette.primary)
            assert overlay.name() == expected.name()
            assert overlay.alpha() == 42
            overlay_colors.add(overlay.name())

        # Every visual theme must tint the artwork with its own palette color.
        assert len(overlay_colors) == len(VISUAL_THEMES)
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_connect_animation_remains_live_above_theme_transition(qt_app, monkeypatch):
    from PySide6.QtCore import QAbstractAnimation
    from PySide6.QtGui import QColor, QPixmap
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget
    from ui_.btn import pulse_button
    from ui_.window.theme_transition import ThemeCrossfade

    monkeypatch.setattr(pulse_button, "system_animations_enabled", lambda: True)
    monkeypatch.setattr(pulse_button, "visual_theme_key", lambda: "lagoon")

    parent = QWidget()
    parent.resize(240, 220)
    parent.setStyleSheet("background: rgb(20, 30, 40);")
    button = pulse_button.PulseButton(parent)
    button.set_diameter(160)
    button.move(40, 30)
    parent.show()
    qt_app.processEvents()
    try:
        button.set_appearance("light")
        button.set_connecting()
        assert button.outer_anim.state() == QAbstractAnimation.State.Running

        # The button face is now the supplied circle artwork rather than a
        # theme-colored fill, while the rectangular widget corners stay transparent.
        button_image = button.grab().toImage()
        normal_corner = button_image.pixelColor(5, 5)
        normal_center = button_image.pixelColor(80, 80)
        assert not (normal_center.green() > normal_center.red() * 1.4)
        assert normal_corner.green() < 90
        button.outer_anim.setCurrentTime(100)
        before = button.outer_anim.currentLoopTime()

        old_snapshot = QPixmap(parent.size())
        old_snapshot.fill(QColor("#ff0000"))
        new_snapshot = parent.grab()
        overlay = ThemeCrossfade(
            parent,
            old_snapshot,
            duration_ms=300,
            live_widgets=(button,),
        )
        assert overlay.set_new_snapshot(new_snapshot)
        overlay.setGeometry(parent.rect())
        overlay.show()
        overlay.raise_()
        overlay.start()
        overlay._set_progress(0.0)
        qt_app.processEvents()

        # The live button is painted from its circular artwork only. Its
        # rectangular widget bounds must keep the previous window snapshot,
        # never inherit the theme's green/palette background as a square tile.
        live_frame = parent.grab().toImage()
        connect_corner = live_frame.pixelColor(45, 35)
        assert connect_corner.red() > 235
        assert connect_corner.green() < 20
        assert connect_corner.blue() < 20
        connect_center = live_frame.pixelColor(120, 110)
        assert not (
            connect_center.red() > 245
            and connect_center.green() < 10
            and connect_center.blue() < 10
        )

        QTest.qWait(90)
        qt_app.processEvents()
        assert overlay.isVisible()
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        assert button.outer_anim.currentLoopTime() > before

        pulse_phase = button._pulse_phase_started_at
        button.set_appearance("light")
        assert button._pulse_phase_started_at == pulse_phase
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        QTest.qWait(70)
        qt_app.processEvents()
        assert button.outer_anim.currentLoopTime() > before + 50
    finally:
        if "overlay" in locals():
            overlay.cancel()
        parent.close()
        parent.deleteLater()
        qt_app.processEvents()





@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_native_tooltip_palette_tracks_the_active_visual_theme(qt_app, mode, visual_theme):
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QToolTip
    from ui_.window.design import apply_tooltip_palette, desktop_palette

    previous = QToolTip.palette()
    expected = desktop_palette(mode, visual_theme)
    try:
        apply_tooltip_palette(mode, visual_theme)
        actual = QToolTip.palette()
        for group in (
            QPalette.ColorGroup.Active,
            QPalette.ColorGroup.Disabled,
            QPalette.ColorGroup.Inactive,
        ):
            assert actual.color(group, QPalette.ColorRole.ToolTipBase) == QColor(expected.surface)
            assert actual.color(group, QPalette.ColorRole.ToolTipText) == QColor(expected.text)
    finally:
        QToolTip.setPalette(previous)



@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_tooltip_style_uses_theme_palette_instead_of_qdarkstyle_black(qt_app, mode, visual_theme):
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QToolTip
    from ui_.window.design import apply_tooltip_palette, desktop_palette, desktop_stylesheet

    stylesheet = desktop_stylesheet(mode, visual_theme)
    assert "QToolTip" in stylesheet
    assert "background: palette(tooltip-base)" in stylesheet
    assert "color: palette(tooltip-text)" in stylesheet

    previous = QToolTip.palette()
    tokens = desktop_palette(mode, visual_theme)
    expected_background = tokens.selected if mode == "dark" else tokens.surface
    try:
        apply_tooltip_palette(mode, visual_theme)
        active = QToolTip.palette()
        for group in (
            QPalette.ColorGroup.Active,
            QPalette.ColorGroup.Disabled,
            QPalette.ColorGroup.Inactive,
        ):
            assert active.color(group, QPalette.ColorRole.ToolTipBase) == QColor(expected_background)
            assert active.color(group, QPalette.ColorRole.ToolTipText) == QColor(tokens.text)
    finally:
        QToolTip.setPalette(previous)


def test_theme_overrides_are_scoped_to_the_active_page_and_preserve_local_qss(
    qt_app, monkeypatch
):
    from types import SimpleNamespace

    import ui
    from PySide6.QtWidgets import QWidget

    monkeypatch.setattr(ui, "desktop_theme_overrides", lambda mode: f"/* {mode} overrides */")

    class ThemePage(QWidget):
        def apply_theme(self, mode):
            self.setStyleSheet(f"QLabel#pageLabel {{ color: {mode}; }}")

    owner = SimpleNamespace(
        _strip_scoped_theme_overrides=ui.Window._strip_scoped_theme_overrides,
        _apply_scoped_theme_overrides=ui.Window._apply_scoped_theme_overrides,
    )
    page = ThemePage()
    try:
        assert ui.Window._ensure_page_theme(owner, page, "light")
        assert page.styleSheet().startswith("/* light overrides */\n")
        assert "QLabel#pageLabel { color: light; }" in page.styleSheet()

        assert ui.Window._ensure_page_theme(owner, page, "dark")
        assert page.styleSheet().startswith("/* dark overrides */\n")
        assert "QLabel#pageLabel { color: dark; }" in page.styleSheet()
        assert "light overrides" not in page.styleSheet()

        assert not ui.Window._ensure_page_theme(owner, page, "dark")
    finally:
        page.deleteLater()
        qt_app.processEvents()


def test_settings_window_keeps_its_own_active_only_theme_scope(qt_app, monkeypatch):
    from types import SimpleNamespace

    import ui
    from PySide6.QtWidgets import QWidget

    monkeypatch.setattr(ui, "desktop_theme_overrides", lambda _mode: "SHOULD NOT BE APPLIED")

    class FakeSettings(QWidget):
        def _apply_active_settings_stylesheet(self, _mode):
            return None

        def apply_theme(self, _mode):
            self.setStyleSheet("SETTINGS ACTIVE PAGE STYLES")

    owner = SimpleNamespace(
        _strip_scoped_theme_overrides=ui.Window._strip_scoped_theme_overrides,
        _apply_scoped_theme_overrides=ui.Window._apply_scoped_theme_overrides,
    )
    settings = FakeSettings()
    try:
        assert ui.Window._ensure_page_theme(owner, settings, "light")
        assert settings.styleSheet() == "SETTINGS ACTIVE PAGE STYLES"
        assert not hasattr(settings, "_torproxy_scoped_theme_overrides")
    finally:
        settings.deleteLater()
        qt_app.processEvents()


def test_main_window_theme_qss_is_not_attached_to_the_root_widget():
    from pathlib import Path

    import ui

    source = Path(ui.__file__).read_text(encoding="utf-8")
    start = source.index("    def _apply_shell_styles(self, mode=None):")
    end = source.index("    def _open_event_log(self):", start)
    shell = source[start:end]

    assert "self.setStyleSheet(" not in shell
    assert "shell_widget.setStyleSheet(scoped_shell_stylesheet)" in shell
    assert "desktop_theme_overrides(mode) + shell_stylesheet" in shell
    assert "application.setPalette(window_palette)" in shell
    assert "page_stack.setStyleSheet" not in shell
    shell_qss = shell.split('shell_stylesheet = f"""', 1)[1].split('"""', 1)[0]
    assert "QStackedWidget#pageStack" not in shell_qss
    assert 'self.stack.setStyleSheet(' in source
    assert '"QStackedWidget#pageStack { background: transparent;' in source
    assert "QWidget#topMenuNavigation" in shell_qss
    assert "_set_palette_surface(" in shell

    settings_source = Path(ui.__file__).parent.joinpath(
        "ui_", "window", "setting_window.py"
    ).read_text(encoding="utf-8")
    assert "setStyleSheet(desktop_stylesheet(" not in settings_source
    assert "app.setStyleSheet(" not in settings_source


def test_settings_dynamic_theme_layer_replaces_old_palette_and_preserves_page_qss(
    qt_app, monkeypatch
):
    from PySide6.QtWidgets import QWidget

    from ui_.window import setting_window

    monkeypatch.setattr(
        setting_window,
        "desktop_theme_overrides",
        lambda mode: f"/* {mode} palette */",
    )
    page = QWidget()
    try:
        page.setStyleSheet("QLabel#privacyLabel { color: red; }")
        setting_window.SettingWindow._apply_settings_dynamic_theme_layer(page, "light")
        assert page.styleSheet().startswith("/* light palette */\\n")
        assert "QLabel#privacyLabel { color: red; }" in page.styleSheet()

        # A page's own apply_theme() is allowed to replace its local stylesheet.
        page.setStyleSheet("QLabel#privacyLabel { color: blue; }")
        setting_window.SettingWindow._apply_settings_dynamic_theme_layer(page, "dark")
        assert page.styleSheet().startswith("/* dark palette */\\n")
        assert "QLabel#privacyLabel { color: blue; }" in page.styleSheet()
        assert "light palette" not in page.styleSheet()
        assert page.styleSheet().count("dark palette") == 1
    finally:
        page.deleteLater()
        qt_app.processEvents()


def test_generic_desktop_theme_colors_follow_application_palette_roles():
    from ui_.window.design import desktop_theme_overrides

    stylesheet = desktop_theme_overrides("dark", "violet")
    assert "QWidget { background-color: palette(window); color: palette(window-text); }" in stylesheet
    assert "background-color: #18202B" not in stylesheet


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_statistics_chart_uses_every_selected_visual_palette(
    qt_app, monkeypatch, mode, visual_theme
):
    from PySide6.QtGui import QColor

    import ui_.window.statistics_window as statistics_module
    from ui_.window.design import desktop_palette
    from ui_.window.statistics_window import TrafficChart

    tokens = desktop_palette(mode, visual_theme)
    monkeypatch.setattr(
        statistics_module,
        "desktop_palette",
        lambda selected_mode: desktop_palette(selected_mode, visual_theme),
    )
    chart = TrafficChart("rate")
    chart.apply_theme(mode)

    assert chart._colors() == (
        QColor(tokens.surface),
        QColor(tokens.border),
        QColor(tokens.muted),
        QColor(tokens.accent),
        QColor(tokens.success),
    )
    chart.deleteLater()
    qt_app.processEvents()


def test_settings_nested_page_theme_is_applied_before_shared_active_layer():
    from pathlib import Path

    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    start = source.index("    def apply_theme(self, mode):")
    end = source.index("    @staticmethod\n    def _apply_control_theme", start)
    method = source[start:end]

    assert method.index("tor_services_panel.apply_theme(mode)") < method.index(
        "self._apply_active_settings_stylesheet(mode, p)"
    )
    assert method.index("apply_theme(mode)") < method.index(
        "self._apply_active_settings_stylesheet(mode, p)"
    )


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_application_palette_updates_active_inactive_and_disabled_groups(
    qt_app, mode, visual_theme
):
    from PySide6.QtGui import QColor, QPalette

    import ui
    from ui_.window.design import desktop_palette

    tokens = desktop_palette(mode, visual_theme)
    palette = ui._build_desktop_palette(QPalette(), tokens)
    expected = {
        QPalette.ColorRole.Window: tokens.canvas,
        QPalette.ColorRole.Base: tokens.field,
        QPalette.ColorRole.AlternateBase: tokens.surface,
        QPalette.ColorRole.ToolTipBase: (
            tokens.selected if mode == "dark" else tokens.surface
        ),
        QPalette.ColorRole.Button: tokens.surface,
        QPalette.ColorRole.Light: tokens.header,
        QPalette.ColorRole.Midlight: tokens.surface,
        QPalette.ColorRole.Dark: tokens.border,
        QPalette.ColorRole.Highlight: tokens.primary,
        QPalette.ColorRole.Mid: tokens.border,
    }
    for group in (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
        QPalette.ColorGroup.Disabled,
    ):
        for role, color in expected.items():
            assert palette.color(group, role) == QColor(color)

    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        for role in (
            QPalette.ColorRole.WindowText,
            QPalette.ColorRole.Text,
            QPalette.ColorRole.ButtonText,
        ):
            assert palette.color(group, role) == QColor(tokens.text)
        assert palette.color(group, QPalette.ColorRole.PlaceholderText) == QColor(tokens.muted)

    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.PlaceholderText,
    ):
        assert palette.color(QPalette.ColorGroup.Disabled, role) == QColor(tokens.disabled)


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_home_status_capsule_transparent_corners_show_the_selected_canvas(
    qt_app, monkeypatch, mode, visual_theme
):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QWidget

    import ui_.window.proxy_window as proxy_window_module
    from ui_.window.design import desktop_palette
    from ui_.window.proxy_window import ConnectionStatusPill

    tokens = desktop_palette(mode, visual_theme)
    monkeypatch.setattr(proxy_window_module, "visual_theme_key", lambda: visual_theme)
    canvas = QWidget()
    canvas.setObjectName("testHomeCanvas")
    canvas.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    canvas.setStyleSheet(f"QWidget#testHomeCanvas {{ background: {tokens.canvas}; }}")
    canvas.resize(220, 100)

    pill = ConnectionStatusPill(canvas)
    pill.setGeometry(60, 25, 100, 48)
    pill.set_theme_mode(mode)
    canvas.show()
    qt_app.processEvents()

    image = QImage(canvas.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    canvas.render(image)

    # The upper-left rounded corner remains transparent and must reveal Home's
    # own canvas; the capsule center is filled by the selected surface token.
    assert image.pixelColor(pill.x() + 3, pill.y() + 3) == QColor(tokens.canvas)
    assert image.pixelColor(pill.x() + pill.width() // 2, pill.y() + pill.height() // 2) == QColor(tokens.surface)
    canvas.close()
    canvas.deleteLater()
    qt_app.processEvents()


def test_home_keeps_its_canvas_over_the_shared_native_client_surface():
    from pathlib import Path

    repository = Path(__file__).resolve().parents[1]
    home_source = (
        repository / "src/ui_/window/proxy_window.py"
    ).read_text(encoding="utf-8")
    window_source = (repository / "src/ui.py").read_text(encoding="utf-8")
    overlay_source = (
        repository / "src/ui_/widgets/overlays.py"
    ).read_text(encoding="utf-8")

    assert "QWidget#homeContent {{\n                background: {p.canvas}; border: none;" in home_source
    assert "NativeClientSurface(self) if IS_LINUX else QWidget(self)" in window_source
    assert "main_surface.setAutoFillBackground(True)" in window_source
    assert "self.setAutoFillBackground(True)" in overlay_source
    assert "QWidget#homeStatusRow {{ background: transparent; border: none; }}" in home_source


def test_home_local_stylesheet_includes_the_live_theme_layer():
    """The dynamic QSS must be attached where Home installs its own stylesheet."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[1].joinpath(
        "src", "ui_", "window", "proxy_window.py"
    ).read_text(encoding="utf-8")
    start = source.index("    def _apply_home_theme(self, mode=None):")
    end = source.index("    def _sync_system_proxy_control_state", start)
    method = source[start:end]

    assert "home_stylesheet = f\"\"\"" in method
    assert "self.home_content.setStyleSheet(" in method
    assert 'home_stylesheet + "\\n" + desktop_theme_overrides(mode)' in method


def test_event_log_local_stylesheet_tracks_live_theme(qt_app, monkeypatch):
    """The hidden/lazy Event Log rebuilds its own QSS with the active palette."""
    import ui_.window.log_window as log_module

    monkeypatch.setattr(
        log_module,
        "desktop_theme_overrides",
        lambda mode: f"/* live {mode} overrides */",
    )
    drawer = log_module.LogWindow()
    try:
        assert drawer.apply_theme("light") is not False
        assert drawer.styleSheet().endswith("/* live light overrides */")

        assert drawer.apply_theme("dark") is not False
        assert drawer.styleSheet().endswith("/* live dark overrides */")
        assert "live light overrides" not in drawer.styleSheet()
    finally:
        drawer.deleteLater()
        qt_app.processEvents()



@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_settings_scroll_viewport_canvas_tracks_active_theme(qt_app, mode, visual_theme):
    from pathlib import Path

    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QScrollArea, QWidget

    from ui_.window.design import desktop_palette
    from ui_.window.setting_window import SettingWindow

    scroll = QScrollArea()
    scroll.setObjectName("settingsScrollArea")
    content = QWidget()
    content.setObjectName("settingsPageContent")
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    viewport = scroll.viewport()
    settings_source = (
        Path(__file__).resolve().parents[1]
        / "src" / "ui_" / "window" / "setting_window.py"
    ).read_text(encoding="utf-8")
    try:
        for selected_mode in (mode, "dark" if mode == "light" else "light"):
            tokens = desktop_palette(selected_mode, visual_theme)
            SettingWindow._apply_settings_scroll_surface_theme(scroll, tokens)
            palette = viewport.palette()
            for group in (
                QPalette.ColorGroup.Active,
                QPalette.ColorGroup.Inactive,
                QPalette.ColorGroup.Disabled,
            ):
                assert palette.color(group, QPalette.ColorRole.Window) == QColor(tokens.canvas)
                assert palette.color(group, QPalette.ColorRole.Base) == QColor(tokens.canvas)
            assert f"background-color: {tokens.canvas}" in viewport.styleSheet()
            assert "QWidget#settingsPageContent {{ background: {p.canvas}; }}" in settings_source
            assert "QScrollArea#settingsScrollArea {{ background: {p.canvas}; border: none; }}" in settings_source
    finally:
        scroll.deleteLater()
        qt_app.processEvents()


def test_shell_titlebar_and_navigation_receive_live_theme_surfaces(qt_app):
    from pathlib import Path

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QWidget

    import ui
    from ui_.window.design import desktop_palette

    widget = QWidget()
    try:
        tokens = desktop_palette("dark", "glacier")
        ui._set_palette_surface(widget, tokens, tokens.header)
        assert widget.autoFillBackground()
        assert widget.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        for group in (
            QPalette.ColorGroup.Active,
            QPalette.ColorGroup.Inactive,
            QPalette.ColorGroup.Disabled,
        ):
            assert widget.palette().color(group, QPalette.ColorRole.Window) == QColor(tokens.header)
            assert widget.palette().color(group, QPalette.ColorRole.Base) == QColor(tokens.header)

        source = Path(ui.__file__).read_text(encoding="utf-8")
        start = source.index("    def _apply_shell_styles(self, mode=None):")
        end = source.index("    def _open_event_log(self):", start)
        shell = source[start:end]
        assert '_set_palette_surface(getattr(self, "title_bar", None), p, menu_surface)' in shell
        assert '_set_palette_surface(getattr(self, "menu_bar", None), p, menu_surface)' in shell
    finally:
        widget.deleteLater()
        qt_app.processEvents()



@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_scoped_page_root_and_scroll_viewports_follow_live_theme(
    qt_app, monkeypatch, mode, visual_theme
):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QScrollArea, QWidget

    import ui
    from ui_.window.design import desktop_palette

    def tokens_by_mode(selected):
        return desktop_palette(selected, visual_theme)

    monkeypatch.setattr(ui, "desktop_palette", tokens_by_mode)
    monkeypatch.setattr(
        ui, "desktop_theme_overrides",
        lambda selected: f"/* live {selected} palette */",
    )

    page = QWidget()
    page.setStyleSheet("QWidget { background: transparent; }")
    scroll = QScrollArea(page)
    scroll.setWidgetResizable(True)
    content = QWidget()
    scroll.setWidget(content)
    try:
        for selected_mode in (mode, "dark" if mode == "light" else "light"):
            tokens = tokens_by_mode(selected_mode)
            ui.Window._apply_scoped_theme_overrides(page, selected_mode)

            assert page.property("torproxyThemeSurface") is True
            assert page.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            assert page.palette().color(
                QPalette.ColorGroup.Active, QPalette.ColorRole.Window
            ) == QColor(tokens.canvas)
            assert 'QWidget[torproxyThemeSurface="true"]' in page.styleSheet()
            assert f"background-color: {tokens.canvas}" in page.styleSheet()
            assert "QWidget { background: transparent; }" in page.styleSheet()

            home_page = QWidget()
            home_page.connection_status_frame = QWidget(home_page)
            try:
                ui.Window._apply_scoped_theme_overrides(home_page, selected_mode)
                assert home_page.property("torproxyThemeSurface") is not True
                assert "torproxyThemeSurface" not in home_page.styleSheet()
            finally:
                home_page.deleteLater()

            viewport = scroll.viewport()
            assert viewport.property("torproxyThemeViewport") is True
            assert viewport.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            for group in (
                QPalette.ColorGroup.Active,
                QPalette.ColorGroup.Inactive,
                QPalette.ColorGroup.Disabled,
            ):
                assert viewport.palette().color(
                    group, QPalette.ColorRole.Window
                ) == QColor(tokens.canvas)
                assert viewport.palette().color(
                    group, QPalette.ColorRole.Base
                ) == QColor(tokens.canvas)
            assert f"background-color: {tokens.canvas}" in viewport.styleSheet()
    finally:
        page.deleteLater()
        qt_app.processEvents()


def test_top_navigation_and_page_stack_surfaces_are_attached_to_their_owners(qt_app):
    from pathlib import Path

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    import ui
    from ui_.widgets.chrome import TopMenuBar
    from ui_.window.design import desktop_palette

    parent = QWidget()
    menu = TopMenuBar(parent)
    tokens = desktop_palette("light", "glacier")
    try:
        assert menu.navigation.objectName() == "topMenuNavigation"
        ui._set_palette_surface(menu.navigation, tokens, tokens.header)
        assert menu.navigation.autoFillBackground()
        assert menu.navigation.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)

        source = Path(ui.__file__).read_text(encoding="utf-8")
        start = source.index("    def _apply_shell_styles(self, mode=None):")
        end = source.index("    def _open_event_log(self):", start)
        shell = source[start:end]
        shell_qss = shell.split('shell_stylesheet = f"""', 1)[1].split('"""', 1)[0]
        assert "QWidget#topMenuNavigation" in shell_qss
        assert "page_stack.setStyleSheet" not in shell
        assert "QStackedWidget#pageStack" not in shell_qss
        assert 'self.stack.setStyleSheet(' in source
        assert '"QStackedWidget#pageStack { background: transparent;' in source
    finally:
        parent.deleteLater()
        qt_app.processEvents()



@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_settings_outer_navigation_and_content_surfaces_follow_live_theme(
    qt_app, mode, visual_theme
):
    from pathlib import Path

    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtWidgets import QStackedWidget, QWidget

    from ui_.window.design import desktop_palette
    from ui_.window.setting_window import SettingWindow

    root = QWidget()
    root.setObjectName("settingsWindowRoot")
    navigation = QWidget(root)
    navigation.setObjectName("settingsNavigation")
    stack = QStackedWidget(root)
    stack.setObjectName("settingsPages")
    try:
        for selected_mode in (mode, "dark" if mode == "light" else "light"):
            tokens = desktop_palette(selected_mode, visual_theme)
            image = QImage(24, 24, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            SettingWindow._paint_settings_canvas(
                painter, QRect(0, 0, 24, 24), tokens.canvas
            )
            painter.end()
            assert image.pixelColor(12, 12) == QColor(tokens.canvas)

            navigation_style = (
                f"QWidget#settingsNavigation {{ background: {tokens.header}; "
                f"border: 1px solid {tokens.border}; }}"
            )
            navigation.setStyleSheet(navigation_style)
            assert tokens.header in navigation.styleSheet()

            stack_style = (
                "QStackedWidget#settingsPages "
                "{ background: transparent; border: none; }"
            )
            stack.setStyleSheet(stack_style)
            assert "background: transparent" in stack.styleSheet()
            assert root.autoFillBackground() is False
            assert navigation.autoFillBackground() is False
            assert stack.autoFillBackground() is False

        source = (
            Path(__file__).resolve().parents[1]
            / "src" / "ui_" / "window" / "setting_window.py"
        ).read_text(encoding="utf-8")
        assert "background-color: palette(window)" not in source
        assert 'self._settings_canvas_color = desktop_palette(' in source
        assert "self._paint_settings_canvas(" in source
        assert "QWidget#settingsWindowRoot { background: transparent;" in source
        assert "QStackedWidget#settingsPages { background: transparent;" in source
        assert "QWidget#settingsNavigation {{ background: {p.header};" in source
    finally:
        root.deleteLater()
        qt_app.processEvents()


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_home_connection_status_capsule_keeps_its_custom_painted_surface(
    qt_app, monkeypatch, mode, visual_theme
):
    from pathlib import Path

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtWidgets import QWidget

    import ui_.window.proxy_window as proxy_module
    from ui_.window.design import desktop_palette
    from ui_.window.proxy_window import ConnectionStatusPill

    def selected_palette(selected_mode, selected_theme=None):
        return desktop_palette(selected_mode, visual_theme)

    def selected_theme():
        return visual_theme

    monkeypatch.setattr(proxy_module, "desktop_palette", selected_palette)
    monkeypatch.setattr(proxy_module, "visual_theme_key", selected_theme)

    parent = QWidget()
    parent.setStyleSheet(
        "QWidget { background-color: palette(window); color: palette(window-text); }"
        "QWidget#connectionStatusFrame { background: transparent; border: none; }"
    )
    pill = ConnectionStatusPill(parent)
    pill.setFixedSize(180, 48)
    pill.set_theme_mode(mode)
    parent.resize(180, 48)
    try:
        parent.show()
        qt_app.processEvents()
        image = QImage(
            pill.size(),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        pill.render(painter)
        painter.end()

        expected = QColor(desktop_palette(mode, visual_theme).surface)
        assert image.pixelColor(90, 24) == expected
        assert pill.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert not pill.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        assert not pill.autoFillBackground()
        assert "background: transparent" in pill.styleSheet()

        source = Path(proxy_module.__file__).read_text(encoding="utf-8")
        assert "QWidget#connectionStatusFrame {{ background: transparent; border: none; }}" in source
    finally:
        parent.deleteLater()
        qt_app.processEvents()


def test_system_proxy_hint_popup_is_parented_to_the_home_page():
    from pathlib import Path

    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(
        encoding="utf-8"
    )

    assert "SystemProxyAutoHintPopup(self, combo)" in source
    assert "SystemProxyAutoHintPopup(combo.window(), combo)" not in source


def test_home_status_row_recovery_action_slots_stay_transparent(qt_app):
    from pathlib import Path

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPalette
    from PySide6.QtWidgets import QToolButton, QWidget

    from ui_.widgets.overlays import NativeClientSurface

    surface = NativeClientSurface()
    surface.resize(116, 48)
    canvas = QColor("#1d1b20")
    palette = surface.palette()
    for group in (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
        QPalette.ColorGroup.Disabled,
    ):
        palette.setColor(group, QPalette.ColorRole.Window, canvas)
    surface.setPalette(palette)

    root = QWidget(surface)
    root.setObjectName("homeContent")
    root.setGeometry(surface.rect())

    row = QWidget(root)
    row.setObjectName("homeStatusRow")
    row.setGeometry(root.rect())

    left_slot = QWidget(row)
    left_slot.setObjectName("homeStatusLeftSlot")
    left_slot.setGeometry(0, 6, 36, 36)

    action_slot = QWidget(row)
    action_slot.setObjectName("homeStatusActionSlot")
    action_slot.setGeometry(80, 6, 36, 36)

    retry_button = QToolButton(left_slot)
    retry_button.setObjectName("startupRecoveryButton")
    retry_button.setGeometry(0, 0, 36, 36)

    bundle_button = QToolButton(action_slot)
    bundle_button.setObjectName("startupBundleButton")
    bundle_button.setGeometry(0, 0, 36, 36)

    # Both action slots remain transparent; only the round controls paint.
    root.setStyleSheet(
        "QWidget#homeContent { background: transparent; border: none; }"
        "QWidget#homeStatusRow { background: transparent; border: none; }"
        "QWidget#homeStatusLeftSlot, QWidget#homeStatusActionSlot "
        "{ background: transparent; border: none; }"
        "QToolButton#startupRecoveryButton, QToolButton#startupBundleButton "
        "{ background: #2a2730; border: 1px solid #554b60; "
        "border-radius: 18px; padding: 0px; }"
        "QWidget { background-color: palette(window); color: palette(window-text); }"
    )

    try:
        surface.show()
        qt_app.processEvents()

        image = QImage(surface.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        surface.render(painter)
        painter.end()

        assert image.pixelColor(2, 8) == canvas
        assert image.pixelColor(18, 24) == QColor("#2a2730")
        assert image.pixelColor(82, 8) == canvas
        assert image.pixelColor(98, 24) == QColor("#2a2730")

        source = (
            Path(__file__).resolve().parents[1]
            / "src" / "ui_" / "window" / "proxy_window.py"
        ).read_text(encoding="utf-8")
        assert 'self._home_status_left_slot.setObjectName("homeStatusLeftSlot")' in source
        assert 'self._home_status_action_slot.setObjectName("homeStatusActionSlot")' in source
        assert "QWidget#homeStatusLeftSlot, QWidget#homeStatusActionSlot" in source
        assert "QToolButton#startupRecoveryButton," in source
        assert "QToolButton#startupBundleButton" in source
    finally:
        surface.deleteLater()
        qt_app.processEvents()



def test_connect_button_host_stays_transparent_after_home_theme_repolish():
    """The expanding Connect viewport is geometry-only, never a painted frame."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[1].joinpath(
        "src", "ui_", "window", "proxy_window.py"
    ).read_text(encoding="utf-8")
    start = source.index("    def _apply_home_theme(self, mode=None):")
    end = source.index("    def _sync_system_proxy_control_state", start)
    method = source[start:end]

    assert "QWidget#connectButtonHost," in method
    assert "QWidget#homeStatusLeftSlot," in method
    assert "QWidget#homeStatusActionSlot" in method
    style_applied = method.index("self.home_content.setStyleSheet(")
    host_guard = method.index("self._home_connect_host.setAttribute(")
    guard_end = method.index(
        "self._home_connect_host.setAutoFillBackground(False)", host_guard
    )
    assert host_guard > style_applied
    assert "Qt.WidgetAttribute.WA_StyledBackground, False" in method[
        host_guard:guard_end
    ]
    assert "self._home_connect_host.setFocusPolicy(Qt.FocusPolicy.NoFocus)" in method
    assert "self._home_connect_host.update()" in method



def test_home_wrapped_tunnel_hint_is_not_fixed_to_a_stale_one_line_height():
    """Responsive word-wrap must be allowed to increase the tunnel hint height."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[1].joinpath(
        "src", "ui_", "window", "proxy_window.py"
    ).read_text(encoding="utf-8")
    start = source.index("    def _update_home_responsive_layout(")
    end = source.index("    def _apply_home_live_resize_update", start)
    method = source[start:end]

    assert "self.system_tunnel_hint_label.setWordWrap(compact_width)" in method
    assert "self.system_tunnel_hint_label.updateGeometry()" in method
    assert "self.system_tunnel_hint.updateGeometry()" in method
    assert "self._home_service_controls_layout.invalidate()" in method
    assert "self.home_layout.invalidate()" in method
    assert "self.system_tunnel_hint.setSizePolicy(" in method
    assert "self._home_proxy_controls.setSizePolicy(" in method
    assert "QSizePolicy.Policy.Preferred" in method
    assert "shared_service_control_height" not in method
    assert "self.system_tunnel_hint.setFixedHeight(" not in method
    assert "self._home_proxy_controls.setFixedHeight(" not in method
    assert "self.system_proxy_mode.setFixedHeight(" not in method



def test_home_dense_resize_policy_releases_space_for_connect():
    """Short windows compact secondary rows before shrinking the primary control."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[1].joinpath(
        "src", "ui_", "window", "proxy_window.py"
    ).read_text(encoding="utf-8")
    start = source.index("    def _update_home_responsive_layout(")
    end = source.index("    def _apply_home_live_resize_update", start)
    method = source[start:end]

    assert 'dense_height = below("dense_height", height, 560)' in method
    assert "self._home_status_row.setMinimumHeight(36 if dense_height else 48)" in method
    assert "self._home_metrics_panel.setFixedHeight(metrics_height)" in method
    assert "56 if dense_height else 66 if very_compact" in method
    assert "28 if dense_height else 36 if compact else 42" in method
    assert "self.system_proxy_mode.setMinimumHeight(26 if dense_height else 32)" in method
    assert "self.system_tunnel_hint_label.setWordWrap(compact_width)" in method
