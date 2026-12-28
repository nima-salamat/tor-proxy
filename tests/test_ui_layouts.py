from __future__ import annotations

import ast
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6")
    try:
        from PySide6.QtWidgets import QApplication
    except (ImportError, OSError) as exc:
        pytest.skip(f"Qt native libraries are unavailable in this environment: {exc}")
    return QApplication.instance() or QApplication([])


def test_application_exit_cancels_bundle_lookups_before_tor_cleanup():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui.py").read_text(encoding="utf-8")
    close_start = source.index("def closeEvent(self, event):")
    close_end = source.index("def _on_proxy_shutdown_complete", close_start)
    close_handler = source[close_start:close_end]

    assert "cancel_background_operations" in close_handler
    assert close_handler.index("cancel_background_operations") < close_handler.index(
        "_request_stop_services"
    )

    shutdown_start = source.index("def _on_proxy_shutdown_complete")
    rollback_handler = source[shutdown_start:]
    assert "resume_background_operations" in rollback_handler


def test_connect_button_image_preference_is_available_in_appearance_settings():
    repository = Path(__file__).resolve().parents[1]
    config = (repository / "src" / "config.py").read_text(encoding="utf-8")
    settings = (
        repository / "src" / "ui_" / "window" / "setting_window.py"
    ).read_text(encoding="utf-8")
    button = (
        repository / "src" / "ui_" / "btn" / "pulse_button.py"
    ).read_text(encoding="utf-8")

    assert '"connect_button_show_image": False' in config
    assert '"connect_button_show_image"' in config
    assert "connectButtonImagePreference" in settings
    assert 'CONFIG.get("connect_button_show_image", False)' in settings
    assert "_set_connect_button_image_preference" in settings
    assert 'CONFIG["connect_button_show_image"] = enabled' in settings
    assert 'getattr(connect_button, "set_image_enabled", None)' in settings
    assert "if callable(set_image_enabled)" in settings
    assert "set_image_enabled(enabled)" in settings
    assert 'CONFIG.get("connect_button_show_image", False)' in button
    assert "if self._show_image_artwork" in button


def test_http_proxy_settings_expose_safe_opt_in_lan_binding():
    repository = Path(__file__).resolve().parents[1]
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    config = (repository / "src" / "config.py").read_text(encoding="utf-8")
    runner = (repository / "src" / "torproxy" / "http_proxy_runner.py").read_text(encoding="utf-8")

    assert '"http_proxy_bind_all_interfaces": False' in config
    assert 'httpProxyLanAccessPreference' in settings
    assert 'http_proxy_lan_access_changed' in settings
    assert '0.0.0.0' in settings
    assert 'no username/password authentication' in settings
    assert 'allow_remote=self.http_bind_all_interfaces' in runner
    assert 'set_http_bind_all_interfaces' in runner


def test_exit_button_icon_tracks_hover_foreground_and_theme(monkeypatch):
    import ui

    calls = []
    monkeypatch.setattr(
        ui.qta, "icon",
        lambda name, color: calls.append((name, color)) or (name, color),
    )

    class _ButtonState:
        _icon_name = "fa6s.right-from-bracket"
        _normal_icon_color = "#202832"
        _hover_icon_color = "#ffffff"
        _hovered = False

        def _sync_icon(self):
            ui.HoverIconButton._sync_icon(self)

        def setIcon(self, icon):
            self.icon = icon

    button = _ButtonState()
    ui.HoverIconButton._sync_icon(button)
    assert button.icon == ("fa6s.right-from-bracket", "#202832")

    # Hover uses the same white foreground configured by the Exit QSS rule.
    ui.HoverIconButton._set_hovered(button, True)
    assert button.icon == ("fa6s.right-from-bracket", "#ffffff")

    # A theme change while hovered must not make the icon disagree with text.
    ui.HoverIconButton.setNormalIconColor(button, "#eff1f4")
    assert button.icon == ("fa6s.right-from-bracket", "#ffffff")

    ui.HoverIconButton._set_hovered(button, False)
    assert button.icon == ("fa6s.right-from-bracket", "#eff1f4")
    assert calls == [
        ("fa6s.right-from-bracket", "#202832"),
        ("fa6s.right-from-bracket", "#ffffff"),
        ("fa6s.right-from-bracket", "#ffffff"),
        ("fa6s.right-from-bracket", "#eff1f4"),
    ]


def test_exit_button_hover_event_handlers_sync_the_icon():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    navigation_source = (repository / "src/ui_/widgets/navigation.py").read_text(encoding="utf-8")
    button_start = navigation_source.index("class HoverIconButton")
    button_end = navigation_source.index("class PageSpinner", button_start)
    button = navigation_source[button_start:button_end]

    assert "def enterEvent(self, event):" in button
    assert "self._set_hovered(True)" in button
    assert "def leaveEvent(self, event):" in button
    assert "self._set_hovered(False)" in button
    assert "def setThemeColors(" in button
    assert "QPushButton#topNavExitButton:hover," in button
    assert "background: {danger_color};" in button
    assert "color: #ffffff;" in button
    assert "border: none;" in button
    assert "self.exit_nav_button.setThemeColors(" in source

def _message_handler_capture():
    from PySide6.QtCore import qInstallMessageHandler

    warnings: list[str] = []
    previous = qInstallMessageHandler(
        lambda _mode, _context, message: warnings.append(message)
        if "QLayout: Attempting to add QLayout" in message
        else None
    )
    return warnings, previous, qInstallMessageHandler


def test_settings_navigation_icons_follow_the_selected_page_and_theme(monkeypatch):
    from types import MethodType, SimpleNamespace
    import ui_.window.setting_window as settings

    class _PageStack:
        def __init__(self):
            self.current = 0

        def count(self):
            return 6

        def setCurrentIndex(self, index):
            self.current = index

    class _Button:
        def __init__(self, checked=False):
            self.checked = checked
            self.icon = None

        def setChecked(self, checked):
            self.checked = checked

        def isChecked(self):
            return self.checked

        def setIcon(self, icon):
            self.icon = icon

    icons = (
        "fa6s.sliders",
        "fa6s.circle-nodes",
        "fa6s.link",
        "fa6s.network-wired",
        "fa6s.shield-halved",
        "fa6s.broom",
    )
    buttons = [_Button(index == 0) for index in range(len(icons))]
    fake = SimpleNamespace(
        page_setting=_PageStack(),
        settings_nav_buttons=buttons,
        settings_nav_icon_names=icons,
        TOR_PAGE_INDEX=1,
        BRIDGES_PAGE_INDEX=2,
        PROXY_PAGE_INDEX=3,
        PRIVACY_PAGE_INDEX=4,
        BLOCKED_HOSTS_PAGE_INDEX=4,
        EXCLUDED_HOSTS_PAGE_INDEX=4,
        RECOVERY_PAGE_INDEX=5,
        # The helper below targets navigation styling, not lazy construction.
        # Mark all destinations as already initialized so it exercises the
        # existing-page path without scheduling asynchronous page builders.
        _settings_initialized=set(range(len(icons))),
        _settings_failed=set(),
        _demote_pending_settings_request=lambda: None,
        _activate_settings_page=lambda _index: None,
        refresh_localized_geometry=lambda: None,
    )
    fake._sync_settings_nav_icons = MethodType(
        settings.SettingWindow._sync_settings_nav_icons, fake
    )
    monkeypatch.setattr(settings, "CONFIG", {"mode": "light"})
    monkeypatch.setattr(settings.qta, "icon", lambda name, color: (name, color))

    settings.SettingWindow._set_settings_page(fake, 2)
    assert fake.page_setting.current == 2
    assert [button.checked for button in buttons] == [
        False, False, True, False, False, False
    ]
    light_palette = settings.desktop_palette("light")
    assert buttons[0].icon == ("fa6s.sliders", light_palette.text)
    assert buttons[2].icon == ("fa6s.link", "#ffffff")

    settings.SettingWindow._set_settings_page(fake, 0)
    assert [button.checked for button in buttons] == [
        True, False, False, False, False, False
    ]
    assert buttons[0].icon == ("fa6s.sliders", "#ffffff")
    assert buttons[2].icon == ("fa6s.link", light_palette.text)

    settings.SettingWindow._sync_settings_nav_icons(fake, "dark")
    dark_palette = settings.desktop_palette("dark")
    assert buttons[0].icon == ("fa6s.sliders", "#ffffff")
    assert buttons[2].icon == ("fa6s.link", dark_palette.text)

    source = Path(settings.__file__).read_text(encoding="utf-8")
    assert "QPushButton#settingsNavButton:checked {{" in source
    assert "background: {p.primary};" in source
    assert "border: 1px solid {p.primary};" in source
    apply_theme_start = source.index("    def apply_theme(self, mode):")
    apply_theme_end = source.index("    @staticmethod", apply_theme_start)
    assert "tor_services_panel" in source[apply_theme_start:apply_theme_end]
    assert "tor_services_panel.apply_theme(mode)" in source[apply_theme_start:apply_theme_end]


def test_bundle_primary_action_icons_follow_button_text_in_both_themes():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")
    start = source.index("def _apply_local_styles")
    end = source.index("def _copy_bundle_source_url", start)
    styles = source[start:end]

    assert 'QPushButton#primaryButton {{ font-weight: 650; color: {text}; }}' in styles
    assert 'self.btn_get_versions.setIcon(qta.icon("fa6s.arrows-rotate", color=text))' in styles
    assert 'self.btn_set_default_version.setIcon(qta.icon("fa6s.check", color=text))' in styles
    assert 'self.btn_retry.setIcon(qta.icon("fa6s.rotate-right", color=text))' in styles


def test_settings_and_main_window_construct_without_duplicate_layout_warning(qt_app, monkeypatch):
    try:
        import ui
        from PySide6.QtWidgets import QWidget
    except (ImportError, OSError) as exc:
        pytest.skip(f"Desktop UI native dependencies are unavailable in this environment: {exc}")

    class _FakeProxyWidget(QWidget):
        def __init__(self, parent=None):
            super().__init__(parent)
            self.tor = SimpleNamespace(path_set=False, MaxCircuitDirtiness=600)
            self.connected = False
            self.running = False

        def _stop_services(self):
            return None

    monkeypatch.setattr(ui, "ProxyWindow", _FakeProxyWidget)
    monkeypatch.setattr(ui, "IS_WINDOWS", False)
    warnings, previous, install_handler = _message_handler_capture()
    window = None
    try:
        window = ui.Window()
        qt_app.processEvents()

        # Settings remains a lightweight loading surface until its queued
        # GUI-thread constructor runs. Repeated navigation must not duplicate it.
        from PySide6.QtTest import QTest

        window._page_load_queue.clear()
        assert window.settingWidget is None
        window._show_setting()
        settings_placeholder = window._page_placeholders[ui.Window.PAGE_SETTINGS]
        assert window.stack.currentWidget() is settings_placeholder
        assert settings_placeholder._is_loading
        assert settings_placeholder.spinner.isHidden()
        assert settings_placeholder._spinner_reveal_timer.isActive()
        assert window._page_states[ui.Window.PAGE_SETTINGS] in {"queued", "loading"}
        window._show_setting()
        assert window._page_placeholders[ui.Window.PAGE_SETTINGS] is settings_placeholder
        # Settings constructs only its General page eagerly. Other destinations
        # remain lightweight placeholders until explicitly selected.
        window.show()
        qt_app.processEvents()
        QTest.qWait(2500)

        assert window.settingWidget is not None
        assert window.stack.currentWidget() is window.settingWidget
        assert window._page_states[ui.Window.PAGE_SETTINGS] == "ready"
        assert ui.Window.PAGE_SETTINGS not in window._page_placeholders
        assert window.stack.currentIndex() == ui.Window.PAGE_SETTINGS
        assert window.stack.count() == ui.Window.PAGE_STATUS + 1
        assert window.settingWidget._settings_initialized == {0}
        assert window.settingWidget.block_hosts_page is None
        assert window.settingWidget.exclude_hosts_page is None
        assert window.settingWidget.exclude_apps_page is None

        settings_labels = [
            button.text() for button in window.settingWidget.settings_nav_buttons
        ]
        assert settings_labels == [
            "General", "Tor", "Bridges", "Proxy", "Privacy", "Recovery",
        ]
        top_labels = [button.text() for button in window.page_nav_buttons]
        assert top_labels == ["Home", "Custom Tor", "Developer Tor", "Settings", "Help"]

        navigation_labels = [
            widget.text()
            for position in range(window.menu_bar.navigation_layout.count())
            if (widget := window.menu_bar.navigation_layout.itemAt(position).widget()) is not None
        ]
        assert navigation_labels == [
            "Home", "Custom Tor", "Developer Tor", "Updates", "Settings", "Help"
        ]
        assert "Block Host" not in top_labels
        assert "Exclude Host" not in top_labels

        window._show_block_host()
        QTest.qWait(1500)
        assert window.stack.currentWidget() is window.settingWidget
        assert window.settingWidget.page_setting.currentIndex() == 4
        assert window.block_host_window is not None
        assert window.exclude_host_window is None
        assert window.settingWidget.privacy_page is not None
        assert window.settingWidget.page_setting.indexOf(window.settingWidget.privacy_page) == 4
        assert window.settingWidget.privacy_tabs.indexOf(window.block_host_window) == 0
        window._show_exclude_host()
        QTest.qWait(1500)
        assert window.stack.currentWidget() is window.settingWidget
        assert window.settingWidget.page_setting.currentIndex() == 4
        assert window.exclude_host_window is not None
        assert window.settingWidget.privacy_tabs.indexOf(window.exclude_host_window) == 1
        assert window.settingWidget.privacy_tabs.currentWidget() is window.exclude_host_window
    finally:
        install_handler(previous)
        if window is not None:
            window.close()
            window.deleteLater()
            qt_app.processEvents()
    assert warnings == []





def test_settings_page_is_warmed_before_first_navigation(qt_app, monkeypatch):
    try:
        import ui
        from PySide6.QtWidgets import QWidget
        from PySide6.QtTest import QTest
    except (ImportError, OSError) as exc:
        pytest.skip(f"Desktop UI native dependencies are unavailable in this environment: {exc}")

    class _FakeProxyWidget(QWidget):
        def __init__(self, parent=None):
            super().__init__(parent)
            self.tor = SimpleNamespace(path_set=False, MaxCircuitDirtiness=600)
            self.connected = False
            self.running = False
            self._core_preparation_complete = False
            self._core_preparation_busy = True

        def _stop_services(self):
            return None

    monkeypatch.setattr(ui, "ProxyWindow", _FakeProxyWidget)
    monkeypatch.setattr(ui, "IS_WINDOWS", False)
    window = ui.Window()
    try:
        window._can_preload_deferred_page = lambda: True
        window.show()
        qt_app.processEvents()
        assert window._page_states[ui.Window.PAGE_SETTINGS] == "unloaded"

        # This is the same readiness transition emitted by Home after its core
        # preparation worker publishes the final ports and runtime state.
        window.proxyWidget._core_preparation_complete = True
        window.proxyWidget._core_preparation_busy = False
        window._resume_deferred_page_loading()
        QTest.qWait(2500)

        assert window._page_states[ui.Window.PAGE_SETTINGS] == "ready"
        assert window.settingWidget is not None
        assert ui.Window.PAGE_SETTINGS not in window._page_placeholders
        prepared_settings = window.settingWidget

        # First navigation must reuse the prepared page; it must not replace it
        # with a loading placeholder or schedule a new import/constructor.
        window._show_setting()
        assert window.stack.currentWidget() is prepared_settings
        assert window._page_states[ui.Window.PAGE_SETTINGS] == "ready"
        assert ui.Window.PAGE_SETTINGS not in window._page_load_queue
    finally:
        window._pause_deferred_page_loading()
        window._page_import_pool.waitForDone(3000)
        window.close()
        window.deleteLater()
        qt_app.processEvents()

def test_deferred_page_failure_keeps_retry_available(qt_app, monkeypatch):
    try:
        import ui
        from PySide6.QtWidgets import QWidget
        from PySide6.QtTest import QTest
    except (ImportError, OSError) as exc:
        pytest.skip(f"Desktop UI native dependencies are unavailable in this environment: {exc}")

    class _FakeProxyWidget(QWidget):
        def __init__(self, parent=None):
            super().__init__(parent)
            self.tor = SimpleNamespace(path_set=False, MaxCircuitDirtiness=600)
            self.connected = False
            self.running = False

        def _stop_services(self):
            return None

    monkeypatch.setattr(ui, "ProxyWindow", _FakeProxyWidget)
    monkeypatch.setattr(ui, "IS_WINDOWS", False)
    window = ui.Window()
    try:
        # Explicit page navigation happens while the desktop window is visible.
        # Showing it also resumes deferred loading after any hide/close pause.
        window.show()
        qt_app.processEvents()
        window._page_load_queue.clear()
        calls = []

        def fail_first_attempt(index):
            calls.append(index)
            raise RuntimeError("temporary page initialization failure")

        monkeypatch.setattr(window, "_build_deferred_page", fail_first_attempt)
        window._show_page(ui.Window.PAGE_BUNDLES)
        placeholder = window._page_placeholders[ui.Window.PAGE_BUNDLES]
        QTest.qWait(1500)

        assert [index for index in calls if index == ui.Window.PAGE_BUNDLES] == [
            ui.Window.PAGE_BUNDLES
        ]
        assert window._page_states[ui.Window.PAGE_BUNDLES] == "failed"
        assert not placeholder.retry_button.isHidden()
        assert window.stack.currentWidget() is placeholder

        def succeed_on_retry(index):
            calls.append(index)
            return QWidget()

        monkeypatch.setattr(window, "_build_deferred_page", succeed_on_retry)
        placeholder.retry_button.click()
        QTest.qWait(1500)

        assert window._page_states[ui.Window.PAGE_BUNDLES] == "ready"
        assert ui.Window.PAGE_BUNDLES not in window._page_placeholders
        assert window.stack.currentWidget() is not placeholder
        assert window.stack.currentWidget() is window.stack.widget(ui.Window.PAGE_BUNDLES)
        assert [index for index in calls if index == ui.Window.PAGE_BUNDLES] == [
            ui.Window.PAGE_BUNDLES,
            ui.Window.PAGE_BUNDLES,
        ]
    finally:
        window.close()
        window.deleteLater()
        qt_app.processEvents()


def test_deferred_page_loading_placeholder_shows_only_a_centered_spinner(qt_app):
    try:
        from PySide6.QtTest import QTest
        from ui import DeferredPagePlaceholder
    except (ImportError, OSError) as exc:
        pytest.skip(f"Desktop UI native dependencies are unavailable in this environment: {exc}")

    placeholder = DeferredPagePlaceholder("Settings")
    try:
        placeholder.resize(640, 480)
        placeholder.set_loading()
        placeholder.show()
        qt_app.processEvents()

        assert placeholder.title_label.isHidden()
        assert placeholder.detail_label.isHidden()
        assert placeholder.retry_button.isHidden()
        assert placeholder.spinner.isHidden()
        assert placeholder._spinner_reveal_timer.isActive()
        QTest.qWait(135)
        qt_app.processEvents()
        assert not placeholder.spinner.isHidden()
        assert placeholder.spinner.size().width() == 38
        assert placeholder.spinner.size().height() == 38

        spinner_center = placeholder.spinner.mapTo(
            placeholder, placeholder.spinner.rect().center()
        )
        placeholder_center = placeholder.rect().center()
        assert abs(spinner_center.x() - placeholder_center.x()) <= 1
        assert abs(spinner_center.y() - placeholder_center.y()) <= 1

        # Error handling remains informative and retryable; only the transient
        # loading state is reduced to the spinner.
        placeholder.set_error("temporary initialization failure")
        qt_app.processEvents()
        assert not placeholder.title_label.isHidden()
        assert not placeholder.detail_label.isHidden()
        assert placeholder.spinner.isHidden()
        assert not placeholder.retry_button.isHidden()

        # A page that finishes before the reveal threshold never flashes a spinner.
        placeholder.set_loading()
        placeholder.set_ready()
        QTest.qWait(135)
        qt_app.processEvents()
        assert placeholder.spinner.isHidden()
    finally:
        placeholder.close()
        placeholder.deleteLater()
        qt_app.processEvents()

def test_deferred_page_loading_is_scheduled_after_home_and_never_builds_qwidgets_in_workers():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    deferred_source = (repository / "src/ui_/window/mixins/deferred_pages.py").read_text(encoding="utf-8")
    navigation_source = (repository / "src/ui_/widgets/navigation.py").read_text(encoding="utf-8")
    main_source = (repository / "src" / "torproxy" / "application.py").read_text(encoding="utf-8")

    # Keep launch fast and pages as placeholders until Home is ready. After
    # core startup, only one page may warm at a time during idle periods.
    assert "self._page_load_queue = deque()" in source
    assert "self._page_preload_queue = deque()" in source
    assert 'self._page_states[page_index] = "unloaded"' in source
    assert "def _resume_deferred_page_loading(self)" in deferred_source
    assert "def _start_deferred_page_preloading(self)" in deferred_source
    assert "def _can_preload_deferred_page(self)" in deferred_source
    assert "self._page_build_timer.start(0 if not is_preload else 35)" in deferred_source
    demand_request = deferred_source[deferred_source.index("def _request_deferred_page") : deferred_source.index("def _schedule_deferred_page_load")]
    assert "self._schedule_deferred_page_load(0)" in demand_request
    assert "_PAGE_PRELOAD_IDLE_GRACE_SECONDS = 0.9" in source
    assert "_PAGE_PRELOAD_GAP_MS = 1100" in source
    assert "while self._page_load_queue" in deferred_source
    assert "self._page_preload_queue.popleft()" in deferred_source
    assert "self._page_import_pool.setMaxThreadCount(1)" in source
    assert "QThread.Priority.LowPriority" in deferred_source
    assert "Worker(self._import_deferred_page_module, index)" in deferred_source
    assert "def _import_deferred_page_module(self, index)" in deferred_source
    assert "module = importlib.import_module(module_name)" in deferred_source
    assert "class PageSpinner(QWidget)" in navigation_source
    assert "self._timer.setInterval(85)" in navigation_source
    assert "placeholder.set_loading()" in deferred_source
    assert "self._page_states[index] = \"failed\"" in deferred_source
    assert "placeholder.set_error(" in deferred_source
    assert "placeholder.retry_requested.connect(" in source
    assert "self._page_load_queue.appendleft(index)" in deferred_source
    assert "Construct one QWidget on the GUI thread" in deferred_source
    assert "win.show()" in main_source
    assert "app.processEvents()" in main_source
    assert main_source.index("app.processEvents()") < main_source.index("QTimer.singleShot(0, win.start_deferred_startup)")


def test_privacy_settings_expose_excluded_apps_and_independent_bypass_options():
    repository = Path(__file__).resolve().parents[1]
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    panel = (repository / "src/ui_/window/exclude_apps_window.py").read_text(encoding="utf-8")
    routing = (repository / "src/torproxy/app_exclusions.py").read_text(encoding="utf-8")
    tunnel = (repository / "src/torproxy/system_tunnel.py").read_text(encoding="utf-8")

    assert '2: ("ui_.window.exclude_apps_window", "ExcludeAppsWindow")' in settings
    assert 'tab_titles = ("Blocked Hosts", "Excluded Hosts", "Excluded Apps")' in settings
    assert 'tabs.addTab(loading, translate_text(title, language))' in settings
    assert 'self.privacy_tabs.insertTab(index, page, tab_text)' in settings
    assert 'self.exclude_apps_page = page' in settings
    assert 'def show_excluded_apps(self):' in settings
    assert '["Application", "Bypass Proxy", "Bypass Tunnel"]' in panel
    assert "HTTP or SOCKS5 proxy" in panel
    assert "QFileDialog.getOpenFileNames(" in panel
    assert "bypass_proxy" in panel and "bypass_tunnel" in panel
    assert "resolve_proxy_client_executable(" in routing
    assert "_build_app_bypass_route_rules(policy_dir)" in tunnel
    assert '"outbound": "direct"' in tunnel
    assert "save_app_exclusions() notifies the live HTTP and SOCKS listeners" in panel
    assert "def _offer_live_tunnel_restart(self):" in panel
    assert "QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No" in panel
    assert "Worker(" in panel and "manager.stop()" in panel and "manager.start(" in panel
    assert "Tor and the HTTP proxy remain running." in panel


def test_layout_source_has_one_owner_per_root_and_no_widget_parented_nested_layout():
    repository = Path(__file__).resolve().parents[1]
    paths = [
        repository / "src" / "ui.py",
        repository / "src/ui_/window/setting_window.py",
        repository / "src/ui_/window/proxy_window.py",
        repository / "src/ui_/window/block_host_window.py",
        repository / "src/ui_/window/exclude_host_window.py",
        repository / "src/ui_/window/statistics_window.py",
    ]
    for path in paths:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        # Root layouts created with QWidget as parent already install themselves.
        # The previously problematic duplicate setLayout calls are therefore forbidden
        # for a variable initialized by Q*Layout(self).
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            parented_layouts = set()
            for child in ast.walk(node):
                if not isinstance(child, ast.Assign) or len(child.targets) != 1:
                    continue
                target = child.targets[0]
                value = child.value
                if (
                    isinstance(target, ast.Name)
                    and isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id in {"QVBoxLayout", "QHBoxLayout", "QGridLayout", "QFormLayout"}
                    and value.args
                    and isinstance(value.args[0], ast.Name)
                    and value.args[0].id == "self"
                ):
                    parented_layouts.add(target.id)
            for child in ast.walk(node):
                if not isinstance(child, ast.Call) or not isinstance(child.func, ast.Attribute):
                    continue
                if child.func.attr != "setLayout" or not child.args:
                    continue
                if isinstance(child.args[0], ast.Name) and child.args[0].id in parented_layouts:
                    pytest.fail(f"{path.name} redundantly attaches parent-owned layout '{child.args[0].id}'")

def test_top_menu_reflows_the_right_island_during_live_resize():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    chrome_source = (repository / "src/ui_/widgets/chrome.py").read_text(encoding="utf-8")
    top_menu = chrome_source[
        chrome_source.index("class TopMenuBar"):
        chrome_source.index("class TopStatusButton")
    ]
    resize_event = top_menu[
        top_menu.index("def resizeEvent"):
        top_menu.index("def changeEvent")
    ]
    native = source[
        source.index("if native_message.message == _WM_ENTERSIZEMOVE"):
        source.index(
            "if (\n                native_message.message == _WM_MOVING"
        )
    ]

    assert "if self._live_resize_active:" in resize_event
    assert "self._apply_responsive_layout()" in resize_event
    assert "self._responsive_resize_timer.start()" in resize_event
    assert "self._live_resize_active" in resize_event
    assert "self._apply_responsive_layout()" in resize_event
    assert "menu_bar.set_live_resize_active(True)" in native
    assert "menu_bar.set_live_resize_active(False)" in native
    moving_start = source.index(
        "if (\n                native_message.message == _WM_MOVING"
    )
    moving_end = source.index(
        "if native_message.message == _WM_NCCALCSIZE", moving_start
    )
    moving_handler = source[moving_start:moving_end]
    assert "and not self._native_size_loop_active" in moving_handler
    assert "notification_button=self.notification_btn" in source


def test_top_menu_is_the_only_page_navigation_and_release_filter_uses_bool():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    chrome_source = (repository / "src/ui_/widgets/chrome.py").read_text(encoding="utf-8")
    top_menu = chrome_source[
        chrome_source.index("class TopMenuBar"):
        chrome_source.index("class TopStatusButton")
    ]
    assert "self.navigation = QWidget(self)" in top_menu
    assert "self._row.addWidget(self.navigation, 1)" in top_menu
    assert "menu_bar.navigation_layout" in ui_source
    assert "sidebar = QFrame" not in ui_source
    assert "self._createMenuBar()" in ui_source

    updater_tree = ast.parse(
        (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")
    )
    filter_method = next(
        node for node in ast.walk(updater_tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_filter_versions"
    )
    set_hidden_calls = [
        node for node in ast.walk(filter_method)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "setHidden"
    ]
    assert set_hidden_calls
    assert all(
        isinstance(call.args[0], ast.Call)
        and isinstance(call.args[0].func, ast.Name)
        and call.args[0].func.id == "bool"
        for call in set_hidden_calls if call.args
    )



def test_window_uses_native_multimonitor_frame_and_persistent_notifications():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    main_source = (repository / "src" / "torproxy" / "application.py").read_text(encoding="utf-8")
    titlebar_source = (repository / "src/ui_/window/custom_titlebar.py").read_text(encoding="utf-8")
    assert "FramelessWindowHint" in ui_source
    assert "def moveEvent" in ui_source
    assert "_screen_for_geometry" in ui_source
    assert "visible_width = min(120" in ui_source
    assert "CustomTitleBar(self)" in ui_source
    assert "startSystemMove" in titlebar_source
    assert "HighDpiScaleFactorRoundingPolicy.PassThrough" in main_source
    assert "QActionGroup" in ui_source and "QPushButton#topNavButton:checked" in ui_source
    assert 'self.notification_btn = TopNotificationButton(self)' in ui_source
    assert 'qta.icon("fa6s.bell"' in ui_source
    assert "def notify_user(self, title, message, level=\"info\")" in ui_source
    assert "page_description" not in ui_source
    assert 'status = "Bundle setup required"' not in ui_source


def test_settings_and_bundle_pages_use_available_height_without_duplicate_subtitles():
    repository = Path(__file__).resolve().parents[1]
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    updater_source = (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")
    proxy_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    expected_settings_nav = (
        'self.settings_nav_titles = ('
        '\n            "General",'
        '\n            "Tor",'
        '\n            "Bridges",'
        '\n            "Proxy",'
        '\n            "Privacy",'
        '\n            "Recovery",'
    )
    assert expected_settings_nav in settings_source
    assert "verify_tor_signatures" in settings_source
    assert "QScrollArea" in settings_source and "setWidgetResizable(True)" in settings_source
    assert "lbl_page_number" not in settings_source
    assert "Browse official release channels" not in updater_source
    # Both lists retain a compact baseline and expand into the available card height.
    assert "self.updates_list.setMinimumHeight(145)" in updater_source
    assert "self.list_tor_versions.setMinimumHeight(145)" in updater_source
    assert "self.updates_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)" in updater_source
    assert "self.list_tor_versions.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)" in updater_source
    assert "available_layout.addWidget(self.updates_list, 1)" in updater_source
    assert "installed_layout.addWidget(self.list_tor_versions, 1)" in updater_source
    pulse_source = (repository / "src/ui_/btn/pulse_button.py").read_text(encoding="utf-8")
    assert "connectPulseButton" in proxy_source
    assert "class PulseButtonHost(QWidget):" in pulse_source
    assert "self.button.set_diameter(diameter)" in pulse_source
    assert "self.setMinimumSize(96, 96)" in pulse_source
    assert "self.setMaximumSize(420, 420)" in pulse_source
    assert "self.setFixedSize(self._diameter, self._diameter)" not in pulse_source
    assert "homeActionCard" not in proxy_source


def test_system_proxy_combo_releases_mouse_focus_on_outside_click(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

    from ui_.window.proxy_window import SystemProxyModeComboBox

    host = QWidget()
    layout = QHBoxLayout(host)
    combo = SystemProxyModeComboBox(host)
    combo.addItem("Set system proxy", "set")
    outside = QPushButton("Outside", host)
    outside.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    layout.addWidget(combo)
    layout.addWidget(outside)
    host.resize(360, 90)
    host.show()
    host.activateWindow()
    try:
        qt_app.processEvents()
        combo.setFocus(Qt.FocusReason.OtherFocusReason)
        qt_app.processEvents()
        assert combo.hasFocus()

        # The combo remains keyboard-operable when interacted with directly.
        QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert combo.hasFocus()

        # A nearby Home control may intentionally use NoFocus; clicking it
        # must still remove the selector's stale :focus appearance.
        QTest.mouseClick(outside, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert not combo.hasFocus()
    finally:
        host.close()
        host.deleteLater()
        qt_app.processEvents()


def test_system_proxy_apply_uses_structured_os_diagnostics():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    start = source.index("    def _manage_system_proxy_detailed(")
    end = source.index("    def clear_proxy_clicked(", start)
    apply_flow = source[start:end]

    assert '_manage_system_proxy_detailed(' in apply_flow
    assert '"set"' in apply_flow
    assert 'payload.get("detail")' in apply_flow
    assert "The operating system did not apply the proxy settings." not in apply_flow
    assert 'level="error"' in apply_flow


def test_system_proxy_manual_overwrite_requires_approval_and_auto_forces():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    backend = (repository / "src/set_proxy.py").read_text(encoding="utf-8")
    translations = (repository / "src/ui_/window/i18n.py").read_text(encoding="utf-8")

    start = source.index("    def _start_system_proxy_set_worker(")
    end = source.index("    def _on_set_proxy_error(", start)
    flow = source[start:end]

    assert "force=automatic" in flow
    assert "if automatic and self.proxy_set" not in flow
    assert 'payload.get("confirmation_required")' in flow
    assert "QMessageBox.question(" in flow
    assert "QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No" in flow
    assert "self._start_system_proxy_set_worker(automatic=False, force=True)" in flow
    assert "Existing system proxy was left unchanged." in flow
    assert 'payload.get("proxy_still_points_to_torproxy") is False' in flow
    assert "set_windows_proxy_detailed(self, *, force: bool = False)" in backend
    assert "set_linux_proxy_detailed(self, *, force: bool = False)" in backend
    assert "self._windows_proxy_is_enabled(current) and not force" in backend
    assert "self._linux_proxy_is_enabled(current) and not force" in backend
    assert '"Replace existing system proxy?":' in translations
    assert '"Existing system proxy was left unchanged.":' in translations


def test_home_uses_circular_animation_proxy_policies_and_left_log_drawer():
    repository = Path(__file__).resolve().parents[1]
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    pulse_source = (repository / "src/ui_/btn/pulse_button.py").read_text(encoding="utf-8")
    log_source = (repository / "src/ui_/window/log_window.py").read_text(encoding="utf-8")
    config_source = (repository / "src" / "config.py").read_text(encoding="utf-8")
    proxy_manager_source = (repository / "src" / "set_proxy.py").read_text(encoding="utf-8")

    assert 'addItem("Set system proxy", "set")' in home_source
    assert 'addItem("Do not change system proxy", "unchanged")' in home_source
    assert 'addItem("Clear system proxy", "clear")' in home_source
    assert 'CONFIG["system_proxy_mode"] = mode' in home_source
    assert "self._apply_system_proxy_mode()" in home_source
    assert 'CONFIG["system_proxy_mode"] == "set"' in home_source
    assert "class PulseButtonHost(QWidget):" in pulse_source
    assert "self.button.set_diameter(diameter)" in pulse_source
    assert "self.setFixedSize(self._diameter, self._diameter)" not in pulse_source
    assert 'QPropertyAnimation(self, b"pulseRadius"' in pulse_source
    assert "drawEllipse(center" in pulse_source
    assert "toggle_state" not in pulse_source
    assert "QWidget#logsDrawer" in log_source
    assert 'widget = self.logs_widget.ensure_widget()' in home_source
    assert 'QPropertyAnimation(widget, property_name, self)' in home_source
    assert 'self._start_logs_animation(b"maximumWidth", target_width)' in home_source
    assert 'self._start_logs_animation(\n                b"geometry",' in home_source
    assert '"system_proxy_mode": "unchanged"' in config_source
    assert 'if action not in {"set", "clear"}' in proxy_manager_source
    assert 'if action == "disable":' in proxy_manager_source
    assert "def disable_windows_proxy(self)" in proxy_manager_source
    assert "def disable_linux_proxy(self)" in proxy_manager_source
    assert "self.proxy_set = False" in home_source
    assert "def _manage_system_proxy_detailed(" in home_source
    assert "proxy_still_points_to_torproxy" in home_source
    assert 'if self.proxy_set and should_restore_proxy and not self._system_proxy_action_busy:' in home_source
    assert '"proxy_restore": proxy_restore_result' in home_source
    assert "TorProxy shutdown was paused because the system proxy could not be safely restored" in home_source
    assert 'if bool(CONFIG.get("system_proxy_auto", True))' in home_source
    assert 'self.clear_proxy_clicked(automatic=True)' in home_source
    assert 'def set_system_proxy_automatic(self, enabled: bool)' in home_source
    assert 'combo.setEnabled(not busy)' in home_source
    assert 'Automatic mode sets the proxy on Tor connection and restores it on disconnect.' in home_source


def test_theme_sync_and_titlebar_use_fontawesome_icons_and_consistent_corner_background():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    titlebar_source = (repository / "src/ui_/window/custom_titlebar.py").read_text(encoding="utf-8")

    assert "QWidget#topMenuBar {{" in ui_source
    assert "QFrame#menuBarCorner {{" in ui_source
    assert "QPushButton#topNavButton:checked" in ui_source
    assert "def _set_theme(self, mode, *, preference=None, visual_theme=None)" in ui_source
    assert "self._parent._set_theme_preference(preference)" in settings_source
    assert "self.theme_mode_buttons = {}" in settings_source
    assert '("system", "System"), ("light", "Light"), ("dark", "Dark")' in settings_source
    assert "navigation_styles(p, \"QPushButton#themeModeOption\")" in settings_source
    assert "def _on_system_color_scheme_changed(self, _scheme=None)" in ui_source
    assert 'qta.icon("fa6s.window-minimize"' in titlebar_source
    assert 'qta.icon("fa6s.window-maximize"' in titlebar_source
    assert 'qta.icon("fa6s.xmark"' in titlebar_source

def test_updates_navigation_keeps_theme_text_color_on_hover():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    navigation_source = (repository / "src/ui_/widgets/navigation.py").read_text(encoding="utf-8")
    shell_start = source.index("def _apply_shell_styles(self, mode=None):")
    shell_end = source.index("def _sync_tray_menu_theme", shell_start)
    shell = source[shell_start:shell_end]
    updates = navigation_source[
        navigation_source.index("class UpdatesMenuButton"):
        navigation_source.index("class HoverIconButton")
    ]

    assert "QPushButton#topNavButton, QToolButton#updatesNavButton {{" in shell
    assert "color: {text};" in shell
    assert "QPushButton#topNavButton:checked, QToolButton#updatesNavButton:checked {{" in shell
    assert "color: {accent};" in shell
    assert "QToolButton#updatesNavButton {{ padding-left: 16px; padding-right: 30px; }}" in shell
    assert "_LABEL_LEFT_INSET = 16" in updates
    assert "_LABEL_RIGHT_INSET = 30" in updates
    assert "def _label_geometry(self):" in updates
    assert "def _menu_indicator_path(self):" in updates
    assert "painter.drawText(" in updates
    assert "painter.drawPath(self._menu_indicator_path())" in updates
    assert "style_painter.drawControl(" not in updates
    assert "QToolButton#updatesNavButton::menu-indicator {{" in shell
    assert "image: none;" in shell
    assert "setMenuIndicatorColor" in updates
    assert "setLabelColor" in updates
    assert "center_x = self.rect().right() - 13" in updates
    assert "center_y = self.rect().bottom() - 8" in updates

def test_updates_nav_icon_and_text_follow_only_the_active_updates_page(monkeypatch):
    pytest.importorskip("qtawesome")
    from types import SimpleNamespace
    import ui
    from ui_.window.design import desktop_palette

    class _Stack:
        def __init__(self, page):
            self.page = page

        def currentWidget(self):
            return self.page

    class _Button:
        icon = None
        checked = None
        indicator_color = None
        label_color = None
        indicator_open = False

        def setIcon(self, icon):
            self.icon = icon

        def setChecked(self, checked):
            self.checked = checked

        def setLabelColor(self, color):
            self.label_color = color

        def setMenuIndicatorColor(self, color):
            self.indicator_color = color

        def setMenuIndicatorOpen(self, opened):
            self.indicator_open = bool(opened)

    updater_page = object()
    tunnel_page = object()
    other_page = object()
    fake = SimpleNamespace(
        stack=_Stack(updater_page),
        updater_window=updater_page,
        tunnel_window=tunnel_page,
        updates_nav_button=_Button(),
    )
    fake._sync_updates_nav_icon = lambda mode=None: ui.Window._sync_updates_nav_icon(fake, mode)
    monkeypatch.setattr(ui, "CONFIG", {"mode": "light"})
    monkeypatch.setattr(ui.qta, "icon", lambda name, color: (name, color))

    light = desktop_palette("light")
    dark = desktop_palette("dark")
    ui.Window._sync_updates_nav_icon(fake, "light")
    assert fake.updates_nav_button.checked is True
    assert fake.updates_nav_button.icon == ("fa6s.cloud-arrow-down", light.accent)
    assert fake.updates_nav_button.indicator_color == light.accent
    assert fake.updates_nav_button.label_color == light.accent

    fake.stack.page = tunnel_page
    ui.Window._sync_updates_nav_icon(fake, "dark")
    assert fake.updates_nav_button.checked is True
    assert fake.updates_nav_button.icon == ("fa6s.cloud-arrow-down", dark.accent)

    fake.stack.page = other_page
    ui.Window._sync_updates_nav_icon(fake, "light")
    assert fake.updates_nav_button.checked is False
    assert fake.updates_nav_button.icon == ("fa6s.cloud-arrow-down", light.text)
    assert fake.updates_nav_button.indicator_color == light.text
    assert fake.updates_nav_button.label_color == light.text

    ui.Window._on_updates_menu_about_to_show(fake)
    assert fake.updates_nav_button.indicator_open is True
    assert fake.updates_nav_button.checked is False
    assert fake.updates_nav_button.icon == ("fa6s.cloud-arrow-down", light.text)

    fake.stack.page = updater_page
    ui.Window._on_updates_menu_about_to_show(fake)
    assert fake.updates_nav_button.checked is True
    assert fake.updates_nav_button.icon == ("fa6s.cloud-arrow-down", light.accent)

    ui.Window._on_updates_menu_about_to_hide(fake)
    assert fake.updates_nav_button.indicator_open is False
    assert fake.updates_nav_button.checked is True
    assert fake.updates_nav_button.indicator_color == light.accent

    fake.stack.page = other_page
    monkeypatch.setattr(ui, "CONFIG", {"mode": "dark"})
    ui.Window._on_updates_menu_about_to_hide(fake)
    assert fake.updates_nav_button.checked is False
    assert fake.updates_nav_button.icon == ("fa6s.cloud-arrow-down", dark.text)
    assert fake.updates_nav_button.indicator_color == dark.text
    assert fake.updates_nav_button.label_color == dark.text

def test_updates_dropdown_chevron_is_inside_the_reserved_bottom_right_slot(qt_app):
    import ui
    from PySide6.QtWidgets import QMenu

    button = ui.UpdatesMenuButton()
    try:
        button.setObjectName("updatesNavButton")
        button.setIcon(ui.qta.icon("fa6s.cloud-arrow-down", color="#64748b"))
        button.setIconSize(ui.QSize(17, 17))
        button.setText("Updates")
        button.resize(160, 36)
        button.setMenu(QMenu(button))

        label_area, icon_rect, text_rect, shown_text = button._label_geometry()
        group_rect = icon_rect.united(text_rect)
        assert shown_text == "Updates"
        assert button._LABEL_LEFT_INSET == 16
        assert button._LABEL_RIGHT_INSET == 30
        assert group_rect.width() > 0
        assert abs(group_rect.center().x() - label_area.center().x()) <= 1
        assert icon_rect.left() >= 16
        assert text_rect.right() <= button.width() - 31
        assert text_rect.left() - icon_rect.right() - 1 == button._ICON_TEXT_SPACING

        button.setMenuIndicatorOpen(False)
        down = button._menu_indicator_path().boundingRect()
        button.setMenuIndicatorOpen(True)
        up = button._menu_indicator_path().boundingRect()
        assert down.center().x() == up.center().x() == button.rect().right() - 13
        assert down.center().y() != up.center().y()
        assert down.left() > label_area.right() - 2

        # Persian labels use exactly the same centered group geometry.
        button.setText("به‌روزرسانی‌ها")
        label_area, icon_rect, text_rect, shown_text = button._label_geometry()
        group_rect = icon_rect.united(text_rect)
        assert shown_text
        assert abs(group_rect.center().x() - label_area.center().x()) <= 1
        assert icon_rect.left() >= button._LABEL_LEFT_INSET
        assert text_rect.right() <= button.width() - button._LABEL_RIGHT_INSET - 1
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()

def test_updates_menu_initialization_avoids_undefined_mode_and_tracks_popup_state():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    navigation_source = (repository / "src/ui_/widgets/navigation.py").read_text(encoding="utf-8")
    menu_builder = source[
        source.index("def _createMenuBar"):
        source.index("def _show_notifications")
    ]
    updates = navigation_source[
        navigation_source.index("class UpdatesMenuButton"):
        navigation_source.index("class HoverIconButton")
    ]

    assert "self._sync_updates_nav_icon()" in menu_builder
    assert "self._sync_updates_nav_icon(mode)" not in menu_builder
    assert "self.updates_menu.aboutToShow.connect(self._on_updates_menu_about_to_show)" in menu_builder
    assert "self.updates_menu.aboutToHide.connect(self._on_updates_menu_about_to_hide)" in menu_builder
    assert "def _on_updates_menu_about_to_show(self):" in source
    assert "def _on_updates_menu_about_to_hide(self):" in source
    assert 'self.updates_nav_button.setIcon(qta.icon("fa6s.cloud-arrow-down", color=color))' in source
    assert "self.updates_nav_button.setChecked(selected)" in source
    assert "color = p.accent if selected else p.text" in source
    assert "self.updates_nav_button.setLabelColor(color)" in source
    assert "self.updates_nav_button.setMenuIndicatorColor(color)" in source
    assert "class UpdatesMenuButton(GlassButtonSurface, QToolButton):" in updates
    assert "QToolButton#updatesNavButton::menu-indicator {{" in source
    assert "subcontrol-position: bottom right;" in source
    assert "QToolButton#updatesNavButton {{ padding-left: 16px; padding-right: 30px; }}" in source
    assert "_LABEL_LEFT_INSET = 16" in updates
    assert "_LABEL_RIGHT_INSET = 30" in updates
    assert "def _label_geometry(self):" in updates
    assert "def _menu_indicator_path(self):" in updates
    assert "center_y = self.rect().bottom() - 8" in updates
    assert "_updates_menu_open" not in source
    assert "image: none;" in source
    assert "painter.drawText(" in updates
    assert "painter.drawPath(self._menu_indicator_path())" in updates

def test_manage_proxy_disable_dispatches_explicit_clear_to_the_current_platform(monkeypatch):
    import set_proxy

    windows_calls = []
    monkeypatch.setattr(set_proxy, "get_os_name", lambda: set_proxy.Os.Windows)
    monkeypatch.setattr(
        set_proxy.Handler,
        "disable_windows_proxy",
        lambda self: windows_calls.append((self.host, self.port)) or True,
    )
    assert set_proxy.manage_proxy("127.0.0.1", 9150, "disable")
    assert windows_calls == [("127.0.0.1", 9150)]

    linux_calls = []
    monkeypatch.setattr(set_proxy, "get_os_name", lambda: set_proxy.Os.Linux)
    monkeypatch.setattr(
        set_proxy.Handler,
        "disable_linux_proxy",
        lambda self: linux_calls.append((self.host, self.port)) or True,
    )
    assert set_proxy.manage_proxy("127.0.0.1", 9151, "disable")
    assert linux_calls == [("127.0.0.1", 9151)]



def test_connect_button_exposes_actual_lifecycle_states_and_white_theme_explicit_colors():
    repository = Path(__file__).resolve().parents[1]
    pulse_source = (repository / "src/ui_/btn/pulse_button.py").read_text(encoding="utf-8")
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    manager_source = (repository / "src/torproxy/tor_manager.py").read_text(encoding="utf-8")

    assert 'self._set_state("connecting", "CONNECTING")' in pulse_source
    assert 'self._set_state("connected", "CONNECTED")' in pulse_source
    assert 'self._connected_feedback_timer.start(1000)' in pulse_source
    assert 'self._set_state("disconnect", "DISCONNECT")' in pulse_source
    assert 'self._set_state("stopping", "DISCONNECTING…")' in pulse_source
    assert "set_disconnect_available" in pulse_source
    assert "self.connect_btn.set_connecting()" in home_source
    assert "self.connect_btn.set_disconnecting()" in home_source
    assert "def _request_stop_services(" in home_source
    assert "worker = Worker(self._stop_services_worker)" in home_source
    assert "def _stop_services_worker(self)" in home_source
    assert 'callback = getattr(self._parent, "_on_proxy_shutdown_complete", None)' in home_source
    assert 'callback(True, "")' in home_source
    assert "Tor startup failed" in home_source
    failure_handler = home_source[
        home_source.index("    def _on_tor_failed("):
        home_source.index("    def _on_services_stopped(", home_source.index("    def _on_tor_failed("))
    ]
    assert "tor_resources_owned" in failure_handler
    assert "backend_managers" in failure_handler
    assert "self._request_stop_services(final_status=" in failure_handler
    assert "Tor rejected its configuration" in manager_source
    assert "Recent Tor log" in manager_source
    assert "QComboBox#systemProxyMode QAbstractItemView" in home_source
    assert "color: {text}" in home_source

def test_menu_actions_use_fontawesome_and_window_restore_reactivates_layouts():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    block_source = (repository / "src/ui_/window/block_host_window.py").read_text(encoding="utf-8")
    exclude_source = (repository / "src/ui_/window/exclude_host_window.py").read_text(encoding="utf-8")
    manager_source = (repository / "src/torproxy/tor_manager.py").read_text(encoding="utf-8")
    main_source = (repository / "src" / "torproxy" / "application.py").read_text(encoding="utf-8")

    for icon_name in (
        "fa6s.house",
        "fa6s.gear",
        "fa6s.code",
        "fa6s.server",
        "fa6s.boxes-stacked",
        "fa6s.circle-question",
        "fa6s.right-from-bracket",
    ):
        assert icon_name in ui_source
    assert "def _refresh_layout_after_restore" in ui_source
    assert "QEvent.Type.WindowStateChange" in ui_source
    assert "SetWindowDisplayAffinity" not in main_source
    assert 'self.settings_nav_icon_names' in settings_source
    assert "def NewCircuitPeriod_changed" in settings_source
    assert "settingsSectionTitle" in settings_source
    assert "hostSearchBox" in block_source and "fa6s.shield-halved" in block_source
    assert "hostSearchBox" in exclude_source and "fa6s.route" in exclude_source
    assert "def _acquire_data_directory_lock" in manager_source
    assert "def _release_data_directory_lock" in manager_source



def test_host_rule_pages_have_searchable_lists_and_theme_refresh_hooks():
    repository = Path(__file__).resolve().parents[1]
    block_source = (repository / "src/ui_/window/block_host_window.py").read_text(encoding="utf-8")
    exclude_source = (repository / "src/ui_/window/exclude_host_window.py").read_text(encoding="utf-8")
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    assert "def apply_theme(self, mode)" in block_source
    assert "def apply_theme(self, mode)" in exclude_source
    assert "def _filter_rules(self, query)" in block_source
    assert "def _filter_rules(self, query)" in exclude_source
    assert "QMenu" in block_source and "fa6s.trash" in block_source
    assert "QMenu" in exclude_source and "fa6s.trash" in exclude_source
    assert '"fa6s.link"' in settings_source
    assert "NewCircuitPeriod" in settings_source



def test_navigation_labels_frameless_pages_and_custom_shortcuts_dialog():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    navigation_source = (repository / "src/ui_/widgets/navigation.py").read_text(encoding="utf-8")
    dialogs_source = (repository / "src/ui_/window/dialogs.py").read_text(encoding="utf-8")
    shortcuts_source = (repository / "src/ui_/window/shortcuts_window.py").read_text(encoding="utf-8")
    deferred_source = (repository / "src/ui_/window/mixins/deferred_pages.py").read_text(encoding="utf-8")

    assert "GlassNavigationButton" in ui_source
    assert "class GlassNavigationButton" in navigation_source
    assert "button.setIcon(qta.icon(icon_name" in ui_source
    assert 'button.setObjectName("topNavButton")' in ui_source
    assert "page_area" not in ui_source
    assert "self.main_layout.addWidget(self.stack, 1)" in ui_source
    assert "QStackedWidget#pageStack { background: transparent; border: none;" in ui_source
    assert ".replaceWidget(" not in ui_source
    assert "self.stack.removeWidget(placeholder)" in deferred_source
    assert "self.stack.insertWidget(index, page)" in deferred_source
    assert "from ui_.window.shortcuts_window import ShortcutsWindow" in deferred_source
    assert "PAGE_HELP = 4" in ui_source
    assert "def _ensure_page_created(self, index)" in deferred_source
    assert "def _show_tunnel_page(self)" in ui_source
    assert "self._show_page(self.PAGE_SYSTEM_TUNNEL)" in ui_source
    assert "class ShortcutsWindow" in shortcuts_source
    assert 'QLabel#shortcutsKeycap' in shortcuts_source
    assert 'tuple(str(CONFIG["global_shortcut"]).split("+"))' in shortcuts_source
    assert "def update_global_shortcut(self, shortcut)" in shortcuts_source
    assert "class QMessageBox:" in dialogs_source

def test_navigation_width_transition_does_not_flash_ellipsis_and_exclude_apps_uses_help_dialog():
    repository = Path(__file__).resolve().parents[1]
    navigation_source = (repository / "src/ui_/widgets/navigation.py").read_text(encoding="utf-8")
    app_source = (repository / "src/ui_/window/exclude_apps_window.py").read_text(encoding="utf-8")
    host_support = (repository / "src/ui_/window/host_policy_support.py").read_text(encoding="utf-8")

    assert "elidedText(" not in navigation_source
    assert 'shown_text = self.text() if has_text else ""' in navigation_source
    assert "ExcludeAppsHelpDialog" in app_source
    assert 'setObjectName("excludedAppsHelpButton")' in app_source
    assert "self.proxy_hint" not in app_source
    assert "self.tunnel_hint" not in app_source
    assert "HostSearchLineEdit" in host_support
    assert "self._leading_icon.paint(" in host_support
    assert "self._leading_icon_rect()" in host_support
    assert "self._search_icon = self._leading_icon" in host_support
    assert "QPainter(self)" in host_support
    assert "self.addAction(" not in host_support
    assert "setTextMargins(text_inset" in host_support
    assert "HostPolicyTunnelApplier" in host_support
    assert "System Tunnel host rules are now active." in host_support


def test_help_page_has_no_empty_trailing_spacer():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/shortcuts_window.py").read_text(encoding="utf-8")

    assert "self.content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)" in source
    assert "self.content_layout.addStretch(1)" not in source
    assert "self.scroll_area = scroll" in source
    assert "self._schedule_scroll_height_update()" in source
    assert "scroll.setMaximumHeight(desired_height)" in source
    assert "root.addWidget(scroll)" in source


def test_help_scroll_area_tracks_content_height_and_only_scrolls_when_needed(qt_app):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QScrollArea
    from ui_.window.shortcuts_window import ShortcutsWindow

    page = ShortcutsWindow()
    page.resize(1400, 950)
    page.show()
    qt_app.processEvents()
    QTest.qWait(30)
    try:
        scroll = page.findChild(QScrollArea, "shortcutsScroll")
        assert scroll is not None

        def content_height():
            layout = scroll.widget().layout()
            width = max(1, scroll.viewport().width())
            if layout.hasHeightForWidth():
                measured = layout.totalHeightForWidth(width)
                if measured > 0:
                    return measured
                return layout.heightForWidth(width)
            return layout.sizeHint().height()

        qt_app.processEvents()
        wide_height = content_height()
        assert scroll.maximumHeight() == wide_height + 2 * scroll.frameWidth()
        assert scroll.height() <= scroll.maximumHeight()
        assert page.footer_label.y() >= scroll.geometry().bottom()

        page.resize(520, 950)
        QTest.qWait(30)
        qt_app.processEvents()
        narrow_height = content_height()
        assert scroll.maximumHeight() == narrow_height + 2 * scroll.frameWidth()
        assert narrow_height >= wide_height

        # When the window is too short for the full list, the scroll area is
        # constrained by the page instead of forcing its content to be clipped.
        page.resize(520, 430)
        QTest.qWait(30)
        qt_app.processEvents()
        assert scroll.height() < scroll.maximumHeight()
        assert scroll.verticalScrollBar().maximum() > 0
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_host_search_icon_is_centered_and_mirrors_rtl(qt_app):
    from PySide6.QtCore import Qt
    from ui_.window.host_policy_support import HostSearchLineEdit

    field = HostSearchLineEdit()
    field.resize(320, 48)
    field.show()
    qt_app.processEvents()
    try:
        ltr_rect = field._leading_icon_rect()
        assert ltr_rect.left() == field._ICON_EDGE
        assert abs(ltr_rect.center().y() - (field.height() - 1) / 2) <= 0.5
        assert field.textMargins().left() == (
            field._ICON_EDGE + field._ICON_SIZE + field._TEXT_ICON_GAP
        )

        field.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        qt_app.processEvents()
        rtl_rect = field._leading_icon_rect()
        assert rtl_rect.right() == field.width() - field._ICON_EDGE - 1
        assert abs(rtl_rect.center().y() - (field.height() - 1) / 2) <= 0.5
        assert field.textMargins().right() == (
            field._ICON_EDGE + field._ICON_SIZE + field._TEXT_ICON_GAP
        )
    finally:
        field.close()
        field.deleteLater()
        qt_app.processEvents()


def test_persian_shortcut_rows_keep_icons_attached_to_the_text_group():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/shortcuts_window.py").read_text(encoding="utf-8")
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")

    assert "class ShortcutRowFrame(QFrame):" in source
    assert 'content_widget.setObjectName("shortcutsRowContent")' in source
    assert 'actions_widget.setObjectName("shortcutsRowActions")' in source
    assert "def set_group_widgets(" in source
    assert "def _apply_group_geometry(self)" in source
    assert "if self._is_rtl:" in source
    assert "self._actions_widget.setGeometry(left, top, actions_width, height)" in source
    assert "self._content_widget.setGeometry(" in source
    assert "row.set_group_widgets(" in source
    assert "content_layout.setDirection(QBoxLayout.Direction.LeftToRight)" in source
    assert "def refresh_localized_geometry(self):" in source
    assert "row.set_persian(is_rtl)" in source
    assert "self._lock_layout_directions(root_layout)" in source
    assert "self.refresh_localized_geometry()" in source
    assert "def _finish_direction_refresh(self)" in source
    assert "QTimer.singleShot(0, self._finish_direction_refresh)" in source
    assert "refresh_direction()" in ui_source


def test_help_rows_keep_wrapper_backgrounds_transparent_and_reapply_ltr_after_qt_direction_changes():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/shortcuts_window.py").read_text(encoding="utf-8")

    assert "QEvent.Type.LayoutDirectionChange" in source
    assert "QEvent.Type.ParentChange" in source
    assert "def _schedule_direction_refresh(self):" in source
    assert "def showEvent(self, event):" in source
    assert 'row.setObjectName("shortcutsRow")' in source
    assert "class ShortcutRowFrame(QFrame)" in source
    assert "row.set_persian(is_rtl)" in source
    assert "self._actions_widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)" in source
    assert (
        "QWidget#shortcutsRowContent, QWidget#shortcutsRowActions,"
        in source
    )
    assert (
        "QFrame#shortcutsRow:hover QWidget#shortcutsRowContent,"
        in source
    )
    assert "background: transparent; border: none;" in source


def test_help_rows_switch_to_persian_rtl_order_and_keep_keycaps_ltr(qt_app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QLabel, QScrollArea, QWidget
    from ui_.window.shortcuts_window import ShortcutsWindow, ShortcutRowFrame

    original_direction = qt_app.layoutDirection()
    page = ShortcutsWindow()
    page._is_persian_language = lambda: True
    page.resize(900, 600)
    page.refresh_localized_geometry()
    page.show()
    qt_app.processEvents()
    try:
        assert page.layoutDirection() == Qt.LayoutDirection.RightToLeft
        scroll = page.findChild(QScrollArea, "shortcutsScroll")
        assert scroll.layoutDirection() == Qt.LayoutDirection.LeftToRight
        assert scroll.widget().layoutDirection() == Qt.LayoutDirection.RightToLeft

        for row, _key_caps in page._shortcut_rows:
            assert isinstance(row, ShortcutRowFrame)
            assert row.layout() is None
            content = row.findChild(QWidget, "shortcutsRowContent")
            actions = row.findChild(QWidget, "shortcutsRowActions")
            assert content.layoutDirection() == Qt.LayoutDirection.RightToLeft
            assert actions.layoutDirection() == Qt.LayoutDirection.LeftToRight
            icon = content.findChild(QLabel, "shortcutsRowIcon")
            title = content.findChild(QLabel, "shortcutsRowTitle")
            key_layout = row.findChild(QHBoxLayout, "shortcutsKeycapsLayout")

            icon_x = icon.mapTo(row, QPoint(0, 0)).x()
            title_x = title.mapTo(row, QPoint(0, 0)).x()
            content_x = content.mapTo(row, QPoint(0, 0)).x()
            actions_x = actions.mapTo(row, QPoint(0, 0)).x()
            assert icon_x > title_x
            assert content_x > actions_x
            assert row._is_rtl is True
            assert key_layout.direction() == QBoxLayout.Direction.LeftToRight

        page._is_persian_language = lambda: False
        page.refresh_localized_geometry()
        qt_app.processEvents()
        for row, _key_caps in page._shortcut_rows:
            content = row.findChild(QWidget, "shortcutsRowContent")
            actions = row.findChild(QWidget, "shortcutsRowActions")
            assert row._is_rtl is False
            assert content.layoutDirection() == Qt.LayoutDirection.LeftToRight
            assert actions.layoutDirection() == Qt.LayoutDirection.LeftToRight
            assert content.mapTo(row, QPoint(0, 0)).x() < actions.mapTo(row, QPoint(0, 0)).x()
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()
        qt_app.setLayoutDirection(original_direction)




def test_application_message_prompts_use_the_shared_custom_dialog():
    repository = Path(__file__).resolve().parents[1]
    paths = (
        "src/torproxy/application.py",
        "src/ui.py",
        "src/ui_/window/setting_window.py",
        "src/ui_/window/proxy_window.py",
        "src/ui_/window/block_host_window.py",
        "src/ui_/window/exclude_host_window.py",
        "src/ui_/window/updater_window.py",
        "src/ui_/window/tunnel_window.py",
    )
    for relative_path in paths:
        source = (repository / relative_path).read_text(encoding="utf-8")
        assert "from ui_.window.dialogs import QMessageBox" in source, relative_path
        assert "from PySide6.QtWidgets import QApplication, QMessageBox" not in source



def test_theme_switch_is_animated_and_exit_confirmation_is_persistent():
    repository = Path(__file__).resolve().parents[1]
    config_source = (repository / "src" / "config.py").read_text(encoding="utf-8")
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    switch_source = (repository / "src/ui_/btn/theme_switch.py").read_text(encoding="utf-8")
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    dialog_source = (repository / "src/ui_/window/dialogs.py").read_text(encoding="utf-8")
    titlebar_source = (repository / "src/ui_/window/custom_titlebar.py").read_text(encoding="utf-8")

    assert '"confirm_exit": True' in config_source
    assert '"confirm_exit"' in config_source
    assert 'self.chk_confirm_exit.setChecked(bool(CONFIG["confirm_exit"]))' in settings_source
    assert 'CONFIG["confirm_exit"] = enabled' in settings_source
    assert 'self.theme_mode_buttons = {}' in settings_source
    assert '("system", "System"), ("light", "Light"), ("dark", "Dark")' in settings_source
    assert 'button.clicked.connect(' in settings_source
    assert 'self._parent._set_theme_preference(preference)' in settings_source
    assert '"theme_preference": "system"' in config_source
    assert 'updates["theme_preference"] = preference' in ui_source
    assert 'self._system_theme_hints.colorSchemeChanged.connect(' in ui_source
    assert 'def _on_system_color_scheme_changed(self, _scheme=None)' in ui_source
    assert 'self._set_theme(mode, preference=mode)' in ui_source
    assert 'self._animation.setDuration(220)' in switch_source
    assert 'self._icons = {' in switch_source
    assert 'icon = self._icons[self._mode]' in switch_source
    assert 'qta.icon(icon_name, color=icon_color)' not in switch_source
    assert 'class ExitConfirmDialog(MessageDialog)' in dialog_source
    assert '"Don\'t ask me again"' in dialog_source
    assert 'self._exit_authorized = True' in ui_source
    assert 'if not getattr(self, "_exit_authorized", False)' in ui_source
    assert "parent.hide_to_tray" in titlebar_source
    assert 'self.tray_toggle_action.triggered.connect(self._toggle_visibility)' in ui_source
    assert 'self.tray_exit_action.triggered.connect(self.ask_close)' in ui_source


def test_close_event_hides_to_tray_unless_exit_was_explicitly_authorized():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    close_event = source[source.index("    def closeEvent(self, event):"):]
    assert close_event.index("event.ignore()") < close_event.index("event.accept()")
    assert 'self.hide_to_tray()' in close_event
    assert 'self.proxyWidget._request_stop_services(final_status="APPLICATION EXIT")' in close_event
    assert "def _on_proxy_shutdown_complete(" in source
    assert "_shutdown_in_progress" in close_event
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    assert "onion_manager.shutdown_runtime()" in home_source
    main_disconnect_worker = home_source[
        home_source.index("    def _stop_services_worker("):
        home_source.index("    def _start_application_exit_tor_cleanup(")
    ]
    exit_tor_worker = home_source[
        home_source.index("    def _stop_independent_tor_runtimes_worker("):
        home_source.index("    def _on_application_exit_tor_cleanup_finished(")
    ]
    stopped_callback = home_source[
        home_source.index("    def _on_services_stopped("):
        home_source.index("    def _on_services_stop_cancelled(")
    ]
    assert "onion_manager.shutdown_runtime()" not in main_disconnect_worker
    assert "self.tor_service_pool.stop_all()" not in main_disconnect_worker
    assert "onion_manager.shutdown_runtime()" in exit_tor_worker
    assert "pool.stop_all()" in exit_tor_worker
    assert "self._start_application_exit_tor_cleanup()" in stopped_callback
    assert '"resume_after_cancelled_shutdown"' in source
    page_source = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")
    rebuild = page_source[page_source.index("    def _rebuild_service_cards("):page_source.index("    def _service_card(")]
    assert "self.empty_label.setVisible(not services)" in rebuild
    assert "self.empty_label.deleteLater()" not in rebuild
    assert "worker.signals.finished.connect(relay.on_finished)" in page_source
    assert "worker.signals.error.connect(relay.on_error)" in page_source


def test_application_exit_final_worker_attempts_developer_and_custom_tor_cleanup():
    from types import SimpleNamespace

    import pytest
    from ui_.window.proxy_window import ProxyWindow

    events = []

    class DeveloperTor:
        def shutdown_runtime(self):
            events.append("developer")
            raise RuntimeError("Developer Tor process identity could not be verified.")

    class CustomTorPool:
        service_ids = ("custom-a", "custom-b")

        def stop_all(self):
            events.append("custom-stop")
            return {"custom-a": None, "custom-b": None}

        def close(self):
            events.append("custom-close")

    host = SimpleNamespace(
        onion_hosting_manager=DeveloperTor(),
        tor_service_pool=CustomTorPool(),
    )

    # A Developer Tor cleanup error must not skip stopping independent Custom
    # Tor profiles; keep the monitor alive while the app remains open so the
    # pool stays available for inspection and a later Exit retry.
    with pytest.raises(RuntimeError, match="Developer Tor shutdown failed"):
        ProxyWindow._stop_independent_tor_runtimes_worker(host)

    assert set(events) == {"developer", "custom-stop"}


def test_application_exit_final_worker_closes_custom_tor_monitor_after_full_cleanup():
    import json
    from types import SimpleNamespace

    from ui_.window.proxy_window import ProxyWindow

    events = []

    class DeveloperTor:
        def shutdown_runtime(self):
            events.append("developer")

    class CustomTorPool:
        service_ids = ("custom-a",)

        def stop_all(self):
            events.append("custom-stop")
            return {"custom-a": None}

        def close(self):
            events.append("custom-close")

    host = SimpleNamespace(
        onion_hosting_manager=DeveloperTor(),
        tor_service_pool=CustomTorPool(),
    )

    result = json.loads(ProxyWindow._stop_independent_tor_runtimes_worker(host))
    assert set(events) == {"developer", "custom-stop", "custom-close"}
    assert events.index("custom-stop") < events.index("custom-close")
    assert result["messages"] == [
        "Developer Tor and its Onion Services stopped.",
        "Stopped 1 isolated Tor service(s).",
    ]


def test_developer_tor_stop_is_available_during_bootstrap(qt_app):
    import threading

    from ui_.window.onion_hosting_page import OnionHostingPage

    cancellation = threading.Event()

    class FakeOnionManager:
        def __init__(self):
            self.cancel_start = None
            self._shutdown_requested = True
            self.resumed = False

        def request_runtime_stop(self, *, cancel_start=False):
            self.cancel_start = cancel_start
            cancellation.set()

        def stop_runtime(self):
            return None

        def resume_after_cancelled_shutdown(self):
            self._shutdown_requested = False
            self.resumed = True

    manager = FakeOnionManager()

    class FakeProxy:
        def _ensure_onion_hosting_manager(self):
            return manager

    page = OnionHostingPage(FakeProxy())
    page._timer.stop()
    page._last_snapshot = {"state": "stopped"}
    page._workers["runtime"] = object()
    page._update_action_states()

    assert page.start_runtime_button.isEnabled() is False
    assert page.stop_runtime_button.isEnabled() is True
    assert page._thread_pool.maxThreadCount() >= 3

    scheduled = []
    page._run = lambda key, callback, *args, **kwargs: scheduled.append(
        (key, callback, args, kwargs)
    )
    page.stop_runtime()

    assert cancellation.is_set()
    assert manager.cancel_start is True
    assert len(scheduled) == 1
    assert scheduled[0][0] == "runtime_stop"
    assert scheduled[0][1] == manager.stop_runtime
    scheduled[0][3]["finished"]("stopped")
    assert manager.resumed is True
    assert manager._shutdown_requested is False

    page._workers["runtime_stop"] = object()
    page._update_action_states()
    assert page.stop_runtime_button.isEnabled() is False

    page._workers.clear()
    page._timer.stop()
    page.deleteLater()
    qt_app.processEvents()


def test_onion_service_dashboard_keeps_empty_label_alive_across_card_refreshes(qt_app):
    from ui_.window.onion_hosting_page import OnionHostingPage

    class FakeOnionManager:
        def runtime_snapshot(self):
            return {
                "state": "stopped",
                "progress": None,
                "message": "Developer Tor is stopped.",
                "network_summary": "Direct connection",
                "version": "",
                "memory_bytes": 0,
                "uptime_seconds": 0,
                "pid": None,
            }

        def services_snapshot(self):
            return []

        def traffic_snapshot(self, service_id=None):
            return {
                "incoming_bytes": 0,
                "outgoing_bytes": 0,
                "connections": 0,
                "http_requests": 0,
                "errors": 0,
                "active_connections": 0,
                "last_activity": "",
            }

        def traffic_events(self, service_id, limit=250):
            return []

    manager = FakeOnionManager()

    class FakeProxy:
        def _ensure_onion_hosting_manager(self):
            return manager

    page = OnionHostingPage(FakeProxy())
    page._timer.stop()
    qt_app.processEvents()

    service = {
        "id": "test-service",
        "display_name": "Test service",
        "local_host": "127.0.0.1",
        "local_port": 8000,
        "onion_port": 80,
        "persistent": True,
        "access_mode": "public",
        "running": False,
        "error": None,
        "address": "",
    }

    # Initial empty refresh -> populated -> empty -> populated must never
    # delete the persistent QLabel or leave a stale Python wrapper.
    assert not page.empty_label.isHidden()
    page._rebuild_service_cards([service])
    qt_app.processEvents()
    assert page.empty_label.isHidden()
    assert len(page._service_card_widgets) == 1

    page._rebuild_service_cards([])
    qt_app.processEvents()
    assert not page.empty_label.isHidden()
    assert len(page._service_card_widgets) == 0

    page._rebuild_service_cards([service, {**service, "id": "test-service-2"}])
    qt_app.processEvents()
    assert page.empty_label.isHidden()
    assert len(page._service_card_widgets) == 2
    assert page.empty_label.text().startswith("No Onion Services yet")

    page._timer.stop()
    page.deleteLater()
    qt_app.processEvents()


def test_dialog_recalculates_size_and_styles_after_screen_change():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/dialogs.py").read_text(encoding="utf-8")
    assert "handle.screenChanged.connect(self._on_screen_changed)" in source
    assert "def _refresh_for_screen_change(self)" in source
    assert 'font-size: 9pt;' in source
    assert "self._place_on_screen(center_on_parent=False)" in source
    assert "self._base_max_size = QSize(680, 16777215)" in source
    assert "self._restore_size_limits()" in source


def test_primary_navigation_uses_slightly_larger_text_and_icons():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    shell_start = source.index("def _apply_shell_styles(self, mode=None):")
    shell_end = source.index("def _sync_tray_menu_theme", shell_start)
    shell = source[shell_start:shell_end]
    assert "font-size: 9pt; font-weight: 600;" in shell
    assert "button.setIconSize(QSize(17, 17))" in source
    assert "self.exit_nav_button.setIconSize(QSize(17, 17))" in source

def test_theme_switch_commits_mode_after_thumb_animation_finishes(qt_app):
    pytest.importorskip("qtawesome")
    from PySide6.QtCore import QAbstractAnimation
    from ui_.btn.theme_switch import ThemeSwitch

    switch = ThemeSwitch("dark")
    emitted = []
    switch.modeChanged.connect(emitted.append)

    switch.toggle()
    assert switch.mode == "dark"
    assert emitted == []
    assert switch.is_animating
    assert switch._thumb_progress < 0.5

    switch._animation.setCurrentTime(switch._animation.duration() // 2)
    assert switch.mode == "dark"
    assert emitted == []
    assert 0.0 < switch._thumb_progress < 1.0
    assert switch._animation.state() == QAbstractAnimation.State.Running

    switch._animation.setCurrentTime(switch._animation.duration())
    assert switch._thumb_progress == 1.0
    assert switch.mode == "light"
    assert emitted == ["light"]

    switch.set_mode("dark")
    assert switch.mode == "dark"
    switch._animation.stop()
    switch.deleteLater()



def test_custom_dialog_keeps_rounded_corners_transparent_and_clamps_to_screen(qt_app):
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtGui import QGuiApplication
    from ui_.window.dialogs import MessageDialog

    dialog = MessageDialog(None, "Bounds", "A short message", level="info")
    assert dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    screen = QGuiApplication.primaryScreen()
    assert screen is not None
    position = dialog.clamp_to_screen(QPoint(-100000, -100000))
    area = screen.availableGeometry()
    assert position.x() >= area.left()
    assert position.y() >= area.top()
    assert position.x() + dialog.width() <= area.right() + 1
    assert position.y() + dialog.height() <= area.bottom() + 1
    dialog.deleteLater()
    qt_app.processEvents()


def test_tray_menu_is_custom_anchored_above_tray_icon():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    placement_source = (repository / "src/ui_/window/tray_placement.py").read_text(encoding="utf-8")
    assert "self.tray_icon.activated.connect(self._on_tray_activated)" in source
    assert "QSystemTrayIcon.ActivationReason.Context" in source
    assert "tray_popup_position(" in source
    assert "anchor.top() - size.height() - gap" in placement_source
    assert "self.tray_menu.move(position)" in source
    assert "self.tray_menu.show()" in source
    assert "self.tray_menu.exec(" not in source
    overlays_source = (repository / "src/ui_/widgets/overlays.py").read_text(encoding="utf-8")
    assert "class TrayPopupFrame(QFrame):" in overlays_source
    assert "self.tray_menu = TrayPopupFrame(self)" in source
    assert "Qt.WindowType.Popup" in overlays_source
    assert "Qt.WindowType.FramelessWindowHint" in overlays_source
    assert "Qt.WindowType.NoDropShadowWindowHint" in overlays_source
    tray_setup = source[
        source.index("self.tray_icon = QSystemTrayIcon"):
        source.index("def _create_window_system_menu")
    ]
    # The desktop environment receives a native context menu, while the
    # activation callback opens the separate custom popup. Never attach the
    # custom popup to QSystemTrayIcon.setContextMenu().
    assert "self.tray_native_menu = QMenu(self)" in tray_setup
    assert "self.tray_icon.setContextMenu(self.tray_native_menu)" in tray_setup
    assert "self.tray_icon.setContextMenu(self.tray_menu)" not in tray_setup

    # All policies derive their icon colors from the active shared palette.
    theme_start = source.index("def _sync_tray_menu_theme(self, mode=None):")
    theme_end = source.index("def _theme_reveal_origin", theme_start)
    theme = source[theme_start:theme_end]
    assert "p = desktop_palette(mode or CONFIG.get" in theme
    assert '"set": p.success' in theme
    assert '"unchanged": p.muted' in theme
    assert '"clear": danger' in theme
    assert "self.tray_menu_layout.addWidget(row)" in source
    assert 'row.setObjectName("trayPolicyRow")' in source
    assert 'button.setObjectName("trayPolicyButton")' in source
    assert 'check_label.setObjectName("trayPolicyCheck")' in source
    assert 'check.setText("✓" if mode == current_mode else "")' in source
    assert "self._set_tray_system_proxy_mode(selected_mode)" in source
    assert "def _sync_tray_system_proxy_actions(self, *_args)" in source
    assert "WA_TranslucentBackground" in overlays_source

def test_theme_switch_thumb_can_be_dragged_in_both_directions(qt_app):
    pytest.importorskip("qtawesome")
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from ui_.btn.theme_switch import ThemeSwitch

    switch = ThemeSwitch("dark")
    emitted = []
    switch.modeChanged.connect(emitted.append)

    press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(20, 20),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    switch.mousePressEvent(press)
    assert switch._pressed_thumb

    move_right = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(55, 20),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    switch.mouseMoveEvent(move_right)
    assert switch._dragging
    assert switch._thumb_progress > 0.5
    assert switch.mode == "light"
    assert emitted == []

    move_left = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(25, 20),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    switch.mouseMoveEvent(move_left)
    assert switch._thumb_progress < 0.5
    assert switch.mode == "dark"
    assert emitted == []

    move_right_again = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(70, 20),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    switch.mouseMoveEvent(move_right_again)
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(70, 20),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    switch.mouseReleaseEvent(release)
    assert switch.mode == "light"
    assert emitted == []
    assert switch.is_animating
    switch._animation.setCurrentTime(switch._animation.duration())
    assert switch._thumb_progress == 1.0
    assert emitted == ["light"]

    switch.deleteLater()
    qt_app.processEvents()


def test_theme_switch_track_is_a_full_capsule_without_startup_repolish():
    repository = Path(__file__).resolve().parents[1]
    switch_source = (repository / "src/ui_/btn/theme_switch.py").read_text(encoding="utf-8")
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")

    assert "track_radius = (self.height() - 2) / 2" in switch_source
    assert "self._progress_from_pointer(position.x() - self._drag_offset_x)" in switch_source
    assert "def mouseMoveEvent(self, event)" in switch_source
    assert "def mouseReleaseEvent(self, event)" in switch_source
    assert "self._warm_icon_pixmaps" in switch_source
    assert "self._prewarm_theme_stylesheets()" not in ui_source
    assert "self._apply_local_theme_styles(alternate_mode)" not in ui_source
    assert "app.setStyleSheet(" not in ui_source
    assert "desktop_theme_overrides(mode)" in ui_source


def test_theme_transition_uses_a_single_cached_snapshot_and_uniform_crossfade():
    repository = Path(__file__).resolve().parents[1]
    theme_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    transition_source = (
        repository / "src/ui_/window/theme_transition.py"
    ).read_text(encoding="utf-8")
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")

    assert "old_snapshot = self.grab()" in ui_source
    assert ui_source.count("self.grab()") >= 2
    assert "new_snapshot = self.grab()" in ui_source
    assert "ThemeCrossfade(" in theme_source
    assert "duration_ms=300" in theme_source
    assert "self._old_snapshot = old_snapshot" in transition_source
    assert "self._progress = 0.0" in transition_source
    assert "painter.setOpacity(1.0 - self._progress)" in transition_source
    assert "painter.drawPixmap(self.rect(), self._old_snapshot)" in transition_source
    assert "self._new_snapshot" in transition_source
    assert "def set_new_snapshot(self, snapshot: QPixmap)" in transition_source
    assert "if self._new_snapshot is None:" in transition_source
    assert "overlay.set_new_snapshot(new_snapshot)" in ui_source
    assert ui_source.index("new_snapshot = self.grab()") < ui_source.index("overlay.start()", ui_source.index("new_snapshot = self.grab()"))
    assert "QPainterPath" not in transition_source
    assert "widget.render(" not in transition_source
    assert "paint_theme_transition" in transition_source
    pulse_source = (repository / "src/ui_/btn/pulse_button.py").read_text(encoding="utf-8")
    assert "def paint_theme_transition(self, painter, offset):" in pulse_source
    assert "def _paint_button_contents(self, painter):" in pulse_source
    assert "WA_StyledBackground, False" in pulse_source
    assert "WA_TranslucentBackground" in transition_source
    assert "WA_TransparentForMouseEvents" in transition_source


def test_theme_switch_uses_centered_dpi_aware_icon_painting():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/btn/theme_switch.py").read_text(encoding="utf-8")
    assert "QVariantAnimation(self)" in source
    assert "round(x + (diameter - icon_size) / 2)" in source
    assert "round(y + (diameter - icon_size) / 2)" in source
    assert "icon.paint(painter, icon_rect, Qt.AlignmentFlag.AlignCenter)" in source



def test_event_log_classifies_levels_and_inserts_plain_text_in_color(qt_app):
    from PySide6.QtGui import QColor
    from ui_.window.design import desktop_palette
    from ui_.window.log_window import LogWindow

    log = LogWindow()
    log.apply_theme("dark")
    assert log._message_level("Tor supervisor failed: control socket closed") == "error"
    assert log._message_level("Retrying after rate limit") == "warning"
    assert log._message_level("Started proxy and tor successfully.") == "success"
    assert log._message_level("arbitrary event", "critical") == "critical"

    log.update_log("<b>literal text</b>", level="error")
    assert log.text_edit.toPlainText() == "<b>literal text</b>"
    block = log.text_edit.document().begin()
    fragment = block.begin().fragment()
    assert fragment.text() == "<b>literal text</b>"
    assert fragment.charFormat().foreground().color() == QColor(
        desktop_palette("dark").danger
    )

    log.apply_theme("light")
    fragment_after_theme = log.text_edit.document().begin().begin().fragment()
    assert fragment_after_theme.charFormat().foreground().color() == QColor(
        desktop_palette("light").danger
    )
    log.deleteLater()
    qt_app.processEvents()


def test_bridge_text_editor_canonicalizes_multi_record_clipboard_paste(qt_app):
    from PySide6.QtCore import QMimeData
    from ui_.window.setting_window import _BridgeTextEdit

    editor = _BridgeTextEdit()
    clipboard = QMimeData()
    clipboard.setText(
        "Bridge OBFS4 192.0.2.10:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc "
        "snowflake 198.51.100.12:443 fingerprint=A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    )
    editor.insertFromMimeData(clipboard)
    assert editor.toPlainText() == (
        "obfs4 192.0.2.10:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc\n"
        "snowflake 198.51.100.12:443 fingerprint=A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    )
    editor.deleteLater()
    qt_app.processEvents()


def test_bridge_settings_normalize_paste_and_render_individual_cards():
    repository = Path(__file__).resolve().parents[1]
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    parser_source = (repository / "src/torproxy/bridges.py").read_text(encoding="utf-8")
    qr_source = (repository / "src/torproxy/bridge_qr.py").read_text(encoding="utf-8")
    manager_source = (repository / "src/torproxy/tor_manager.py").read_text(encoding="utf-8")

    assert "class _BridgeTextEdit(QTextEdit)" in settings_source
    assert "parsed = parse_bridge_text(pasted)" in settings_source
    assert "self.insertPlainText" in settings_source
    assert "def _refresh_bridge_cards(self, records, *, removable=True)" in settings_source
    assert 'card.setObjectName("bridgeCard")' in settings_source
    assert 'remove_button.clicked.connect(partial(self.remove_bridge_record, record))' in settings_source
    assert 'copy_button.clicked.connect(partial(self.copy_bridge_record, record, copy_button))' in settings_source
    assert "bridgeCopyFeedbackTimer" in settings_source
    assert "copyFeedbackActive" in settings_source
    assert "def _canonicalize_bridge_editor(self)" in settings_source
    assert "SUPPORTED_BRIDGE_TRANSPORTS = (\"obfs4\", \"snowflake\", \"webtunnel\", \"meek_lite\")" in parser_source
    assert "return list(parse_bridge_text(text).records)" in qr_source
    assert "from .bridges import SUPPORTED_BRIDGE_TRANSPORTS, normalize_sni_hostname, parse_bridge_text" in manager_source


def test_bridge_cards_show_only_control_port_verified_active_bridge():
    repository = Path(__file__).resolve().parents[1]
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    runner_source = (repository / "src" / "tor.py").read_text(encoding="utf-8")
    manager_source = (repository / "src/torproxy/tor_manager.py").read_text(encoding="utf-8")
    bridge_source = (repository / "src/torproxy/bridges.py").read_text(encoding="utf-8")

    assert "bridge_usage_changed = Signal(object)" in runner_source
    assert "get_active_bridge_fingerprints()" in runner_source
    assert "def get_active_bridge_fingerprints(self)" in manager_source
    assert 'self._controller.get_circuits()' in manager_source
    assert 'bridge_identity_fingerprint(record)' in settings_source
    assert "✓ Connected · observed as the first hop of a built circuit" in settings_source
    assert 'QLabel#bridgeUsageStatus[usageState="active"]' in settings_source
    assert "def bridge_identity_fingerprint(record: str) -> str | None:" in bridge_source
    assert "fingerprint=" in bridge_source


def test_exit_ip_check_is_guarded_logged_and_never_uses_direct_fallback():
    repository = Path(__file__).resolve().parents[1]
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    worker_source = (repository / "src/ui_/worker/worker.py").read_text(encoding="utf-8")
    ip_source = (repository / "src/torproxy/ip_check.py").read_text(encoding="utf-8")
    main_source = (repository / "src" / "torproxy" / "application.py").read_text(encoding="utf-8")

    assert "if self._exit_ip_check_busy:" in home_source
    assert "self.thread_pool.start(worker)" in home_source
    assert "worker.signals.error.connect(self._on_exit_ip_failed)" in home_source
    assert "def _finish_exit_ip_check(self):" in home_source
    assert "finally:\n            self._finish_exit_ip_check()" in home_source
    handler_start = home_source.index("def whatismyip_clicked(self):")
    handler_end = home_source.index("@staticmethod", handler_start)
    exit_ip_handler = home_source[handler_start:handler_end]
    finish_start = home_source.index("def _finish_exit_ip_check(self):")
    finish_end = home_source.index("def _on_exit_ip_checked", finish_start)
    finish_handler = home_source[finish_start:finish_end]
    assert "self.btn_whatismyip.setEnabled(False)" not in exit_ip_handler
    assert "self.btn_whatismyip.setEnabled(True)" not in finish_handler
    assert "logger.warning(\"Background task failed (%s): %s\", task_name, exc)" in worker_source
    assert "logger.exception(\"Unexpected background task failure (%s).\", task_name)" in worker_source
    assert "direct requests are disabled" in ip_source
    assert "session.trust_env = False" in ip_source
    assert "faulthandler.enable(file=handle, all_threads=True)" in main_source
    assert '"torproxy-crash.log"' in main_source




def test_webtunnel_sni_setting_defaults_to_url_host_and_supports_custom_presets():
    repository = Path(__file__).resolve().parents[1]
    config_source = (repository / "src" / "config.py").read_text(encoding="utf-8")
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    runner_source = (repository / "src" / "tor.py").read_text(encoding="utf-8")
    manager_source = (repository / "src/torproxy/tor_manager.py").read_text(encoding="utf-8")
    bridge_source = (repository / "src/torproxy/bridges.py").read_text(encoding="utf-8")

    assert '"webtunnel_sni_imitation": ""' in config_source
    assert '"webtunnel_use_default_tls": True' in config_source
    assert "webtunnelDefaultTlsPreference" in settings_source
    assert "def save_webtunnel_default_tls(self, enabled: bool):" in settings_source
    assert '"Use the hostname in url= (default; no override)", ""' in settings_source
    assert '"www.google.com"' in settings_source
    assert "def save_webtunnel_sni_imitation(self):" in settings_source
    assert 'webtunnel_sni_imitation=str(CONFIG["webtunnel_sni_imitation"] or "")' in runner_source
    assert "normalize_sni_hostname(settings.webtunnel_sni_imitation or \"\")" in manager_source
    assert 'tokens.append("utls=none")' in manager_source
    assert 'webtunnel_use_default_tls=bool(CONFIG["webtunnel_use_default_tls"])' in runner_source
    assert 'record += " sni-imitation=" + sni_imitation' in manager_source
    assert "def normalize_sni_hostname(value: str) -> str:" in bridge_source
    assert "sni-imitation=" in bridge_source


def test_automatic_bridge_cleanup_is_opt_in_and_conservative():
    repository = Path(__file__).resolve().parents[1]
    config_source = (repository / "src" / "config.py").read_text(encoding="utf-8")
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    runner_source = (repository / "src" / "tor.py").read_text(encoding="utf-8")
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    checker_source = (repository / "src/torproxy/bridge_health.py").read_text(encoding="utf-8")

    assert '"auto_prune_bridges": False' in config_source
    assert '"auto_prune_bridges"' in config_source
    assert 'self.chk_auto_prune_bridges.toggled.connect(self.auto_prune_bridges_changed)' in settings_source
    assert 'CONFIG["auto_prune_bridges"]' in runner_source
    assert 'if not result.working:' in runner_source
    assert 'return self.original' in checker_source
    assert 'bool(self.working and self.failed)' in checker_source
    assert 'self.tor.bridges_updated.connect(self._sync_bridge_editor)' in home_source
    assert 'refresh = getattr(settings_page, "set_bridges", None)' in home_source
    assert "if callable(refresh):" in home_source



def test_global_hotkey_is_configurable_and_uses_native_session_recovery():
    repository = Path(__file__).resolve().parents[1]
    config_source = (repository / "src" / "config.py").read_text(encoding="utf-8")
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    deferred_source = (repository / "src/ui_/window/mixins/deferred_pages.py").read_text(encoding="utf-8")
    hotkeys_source = (repository / "src/torproxy/hotkeys.py").read_text(encoding="utf-8")

    dialogs_source = (repository / "src/ui_/window/dialogs.py").read_text(encoding="utf-8")
    shortcuts_source = (repository / "src/ui_/window/shortcuts_window.py").read_text(encoding="utf-8")

    assert '"global_shortcut": "Ctrl+Alt+P"' in config_source
    assert "QKeySequenceEdit" not in settings_source
    assert "global_shortcut" not in settings_source
    assert "def _global_shortcut_changed" not in settings_source
    assert "class ShortcutCaptureDialog" in dialogs_source
    assert "press Enter to save" in dialogs_source
    assert "def change_global_shortcut(self)" in shortcuts_source
    assert 'self.change_shortcut_button.clicked.connect(self.change_global_shortcut)' in shortcuts_source
    assert "QKeySequenceEdit" not in shortcuts_source
    assert 'HotkeyManager(on_error=self.hotkey_error_signal.emit)' in deferred_source
    assert 'self.hotkey_manager.register(' in deferred_source
    assert 'self._ensure_hotkey_manager()' in ui_source
    assert 'self.hotkey_manager.update_shortcut("window_visibility", normalized)' in ui_source
    assert 'CONFIG["global_shortcut"] = normalized' in ui_source
    assert 'hotkey_manager = getattr(self, "hotkey_manager", None)' in ui_source
    assert 'if hotkey_manager is not None:\n            hotkey_manager.stop()' in ui_source
    assert 'RegisterHotKey' in hotkeys_source
    assert 'WTSRegisterSessionNotification' in hotkeys_source
    assert 'WTS_SESSION_UNLOCK' in hotkeys_source
    assert 'PBT_APMRESUMEAUTOMATIC' in hotkeys_source
    assert '_schedule_recovery_retries()' in hotkeys_source
    assert '_reconfigure_done.wait(4)' in hotkeys_source
    assert 'keyboard.add_hotkey' in hotkeys_source  # fallback only, not the Windows path
    assert 'keyboard.add_hotkey(\'ctrl+alt+p\'' not in ui_source



def test_shortcut_capture_dialog_captures_confirms_and_allows_retry(qt_app):
    from PySide6.QtCore import Qt, QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QDialog
    from ui_.window.dialogs import ShortcutCaptureDialog

    dialog = ShortcutCaptureDialog(None, "Ctrl+Alt+P")
    dialog._begin_listening()
    chord = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_K,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    dialog.keyPressEvent(chord)
    assert dialog._captured_shortcut is None
    assert dialog._pending_shortcut == "Ctrl+Shift+K"
    assert not dialog.apply_button.isEnabled()
    assert dialog.capture_value.text() == "Ctrl+Shift+K"

    release = QKeyEvent(
        QEvent.Type.KeyRelease,
        Qt.Key.Key_K,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    dialog.keyReleaseEvent(release)
    assert dialog._captured_shortcut == "Ctrl+Shift+K"
    assert dialog.apply_button.isEnabled()

    dialog._begin_listening()
    assert dialog._captured_shortcut is None
    assert not dialog.apply_button.isEnabled()

    dialog.keyPressEvent(chord)
    release_again = QKeyEvent(
        QEvent.Type.KeyRelease,
        Qt.Key.Key_K,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    dialog.keyReleaseEvent(release_again)
    enter = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    dialog.keyPressEvent(enter)
    assert dialog.shortcut == "Ctrl+Shift+K"
    assert dialog.result() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    qt_app.processEvents()



def test_custom_message_dialog_can_copy_the_exact_displayed_text(qt_app):
    from PySide6.QtWidgets import QApplication
    from ui_.window.dialogs import MessageDialog

    message = "A custom notification message that should be copied exactly."
    dialog = MessageDialog(None, "Notification details", message, level="warning")
    assert dialog.copy_button.text() == "Copy text"
    dialog.copy_button.click()
    assert QApplication.clipboard().text() == message
    assert dialog.copy_button.text() == "Copied"
    dialog.deleteLater()
    qt_app.processEvents()


def test_shortcut_capture_displays_chord_and_suppresses_qt_shortcut_override(qt_app):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from ui_.window.dialogs import ShortcutCaptureDialog

    dialog = ShortcutCaptureDialog(None, "Ctrl+Alt+P")
    dialog._begin_listening()
    override = QEvent(QEvent.Type.ShortcutOverride)
    assert dialog.event(override) is True
    assert override.isAccepted()

    chord = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_K,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    dialog.keyPressEvent(chord)
    assert dialog.capture_value.text() == "Ctrl+Shift+K"
    assert dialog._captured_shortcut is None
    assert dialog._pending_shortcut == "Ctrl+Shift+K"
    assert not dialog.apply_button.isEnabled()
    dialog.keyReleaseEvent(
        QKeyEvent(
            QEvent.Type.KeyRelease,
            Qt.Key.Key_K,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        )
    )
    assert dialog._captured_shortcut == "Ctrl+Shift+K"
    assert dialog.apply_button.isEnabled()
    assert dialog.height() >= dialog.minimumHeight()
    dialog.reject()
    dialog.deleteLater()
    qt_app.processEvents()




def test_shortcut_capture_shows_modifiers_and_key_during_keydown(qt_app):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from ui_.window.dialogs import ShortcutCaptureDialog

    dialog = ShortcutCaptureDialog(None, "Ctrl+Alt+P")
    dialog._begin_listening()
    dialog.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
    )
    assert dialog.capture_value.text() == "Ctrl"
    assert dialog._captured_shortcut is None

    dialog.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    )
    assert dialog.capture_value.text() == "Ctrl+K"
    assert dialog._pending_shortcut == "Ctrl+K"
    assert dialog._captured_shortcut is None
    assert not dialog.apply_button.isEnabled()

    dialog.keyReleaseEvent(
        QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    )
    assert dialog._captured_shortcut == "Ctrl+K"
    assert dialog.apply_button.isEnabled()
    dialog.reject()
    dialog.deleteLater()
    qt_app.processEvents()

def test_shortcut_capture_uses_shared_scope_to_pause_global_and_local_shortcuts():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    page_source = (repository / "src/ui_/window/shortcuts_window.py").read_text(encoding="utf-8")
    hotkeys_source = (repository / "src/torproxy/hotkeys.py").read_text(encoding="utf-8")
    dialogs_source = (repository / "src/ui_/window/dialogs.py").read_text(encoding="utf-8")

    assert "def shortcut_capture_scope(self)" in ui_source
    assert "action.setEnabled(False)" in ui_source
    assert "manager.suspend()" in ui_source and "manager.resume()" in ui_source
    assert "with capture_scope:" in page_source
    assert "def suspend(self)" in hotkeys_source and "def resume(self)" in hotkeys_source
    assert "QKeySequence(combined)" in dialogs_source
    assert "from PySide6.QtGui import QGuiApplication, QKeySequence" in dialogs_source


def test_custom_message_font_and_screen_change_refresh_are_dpi_aware():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/dialogs.py").read_text(encoding="utf-8")
    assert "handle.screenChanged.connect(self._on_screen_changed)" in source
    assert "screen.logicalDotsPerInchChanged.connect(self._on_screen_dpi_changed)" in source
    assert "QTimer.singleShot(120, self._refresh_for_screen_change)" in source
    assert "font-size: 9pt;" in source
    assert "self.adjustSize()" in source


def test_shortcut_capture_event_is_safe_during_qdialog_initialization(qt_app):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from ui_.window.dialogs import ShortcutCaptureDialog

    dialog = ShortcutCaptureDialog(None, "Ctrl+Alt+P")
    # Qt virtual event callbacks can run before subclass state is fully set.
    del dialog._listening
    override = QEvent(QEvent.Type.ShortcutOverride)
    result = dialog.event(override)
    assert isinstance(result, bool)

    # The real capture path still works after restoring the listening state.
    dialog._begin_listening()
    dialog.keyPressEvent(
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_K,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        )
    )
    assert dialog.capture_value.text() == "Ctrl+Shift+K"
    dialog.reject()
    dialog.deleteLater()
    qt_app.processEvents()


def test_custom_notification_dialog_keeps_copy_action_available(qt_app):
    from PySide6.QtWidgets import QApplication
    from ui_.window.dialogs import MessageDialog

    message = "Global shortcut could not be registered (Win32 error 1409)."
    dialog = MessageDialog(None, "Global shortcut", message, level="warning")
    assert dialog.copy_button.text() == "Copy text"
    dialog.copy_button.click()
    assert QApplication.clipboard().text() == message
    assert dialog.copy_button.text() == "Copied"
    dialog.deleteLater()
    qt_app.processEvents()



def test_qr_scan_canvas_paints_frame_and_marker_in_shared_geometry():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/qrcode_widget.py").read_text(encoding="utf-8")

    assert "class _ScanOverlay(QWidget)" in source
    assert "painter.drawImage(image_rect, self._frame)" in source
    assert "image_rect.left() + (source_width - 1 - x) * scale_x" in source
    assert "self.scan_overlay = _ScanOverlay(self.preview_panel)" in source
    assert "self.camera_label" not in source
    assert "QPixmap" not in source
    assert "def set_detected(self, corners, source_size)" in source
    assert "self._timer.stop()" in source


def test_theme_crossfade_blends_the_old_frame_over_the_new_live_widgets(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainter, QPixmap
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QWidget

    from ui_.window.theme_transition import ThemeCrossfade

    class _LivePaintWidget(QWidget):
        def __init__(self, parent):
            super().__init__(parent)
            self.paint_color = QColor(0, 255, 0)

        def paint_theme_transition(self, painter, offset):
            painter.save()
            painter.translate(offset)
            painter.fillRect(QRect(0, 0, self.width(), self.height()), self.paint_color)
            painter.restore()

    parent = QWidget()
    parent.resize(120, 80)
    parent.setStyleSheet("background-color: rgb(0, 0, 255);")
    live_widget = _LivePaintWidget(parent)
    live_widget.setGeometry(70, 30, 30, 24)
    live_widget.show()
    parent.show()
    qt_app.processEvents()

    old_snapshot = QPixmap(parent.size())
    old_snapshot.fill(QColor("red"))
    old_painter = QPainter(old_snapshot)
    old_painter.fillRect(QRect(50, 20, 20, 20), QColor("yellow"))
    old_painter.end()
    new_snapshot = QPixmap(parent.size())
    new_snapshot.fill(QColor("blue"))
    new_painter = QPainter(new_snapshot)
    new_painter.fillRect(QRect(50, 20, 20, 20), QColor("cyan"))
    new_painter.end()
    transition = ThemeCrossfade(
        parent, old_snapshot, duration_ms=400, live_widgets=(live_widget,)
    )
    assert transition.set_new_snapshot(new_snapshot)
    transition.show()
    transition._set_progress(0.0)
    qt_app.processEvents()

    assert transition.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert transition.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert transition._animation.duration() == 400
    old_frame = parent.grab().toImage()
    old_pixel = old_frame.pixelColor(10, 10)
    old_input_pixel = old_frame.pixelColor(55, 25)
    live_pixel = old_frame.pixelColor(80, 40)
    assert old_pixel.red() > 240 and old_pixel.blue() < 20
    assert old_input_pixel.red() > 240 and old_input_pixel.green() > 240
    assert old_input_pixel.blue() < 20
    # The animated child stays live above the cached full-window snapshot.
    assert live_pixel.green() > 240 and live_pixel.red() < 20

    transition._set_progress(0.5)
    qt_app.processEvents()
    mixed_frame = parent.grab().toImage()
    mixed_pixel = mixed_frame.pixelColor(10, 10)
    mixed_input_pixel = mixed_frame.pixelColor(55, 25)
    mixed_live_pixel = mixed_frame.pixelColor(80, 40)
    assert 80 < mixed_pixel.red() < 180
    assert 80 < mixed_pixel.blue() < 180
    assert 80 < mixed_input_pixel.red() < 180
    assert mixed_input_pixel.green() > 240
    assert 80 < mixed_input_pixel.blue() < 180
    assert mixed_live_pixel.green() > 240
    assert mixed_live_pixel.red() < 20

    live_widget.paint_color = QColor(255, 255, 0)
    live_widget.update()
    qt_app.processEvents()
    changing_live_frame = parent.grab().toImage()
    changing_live_pixel = changing_live_frame.pixelColor(80, 40)
    assert changing_live_pixel.red() > 240 and changing_live_pixel.green() > 240

    transition._set_progress(1.0)
    qt_app.processEvents()
    new_frame = parent.grab().toImage()
    new_background = new_frame.pixelColor(10, 10)
    new_input_pixel = new_frame.pixelColor(55, 25)
    new_live_widget = new_frame.pixelColor(80, 40)
    assert new_background.blue() > 240 and new_background.red() < 20
    assert new_input_pixel.green() > 240 and new_input_pixel.blue() > 240
    assert new_input_pixel.red() < 20
    assert new_live_widget.red() > 240 and new_live_widget.green() > 240
    assert new_live_widget.blue() < 20

    transition.cancel()
    parent.close()
    parent.deleteLater()
    qt_app.processEvents()


def test_main_window_theme_changes_use_a_low_cost_crossfade():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    transition_source = (
        repository / "src/ui_/window/theme_transition.py"
    ).read_text(encoding="utf-8")

    assert "ThemeCrossfade(" in ui_source
    assert "overlay.start()" in ui_source
    assert "QTimer.singleShot(" in ui_source[
        ui_source.index("def _set_theme(self, mode,"):
        ui_source.index("def _apply_theme_change", ui_source.index("def _set_theme(self, mode,"))
    ]
    assert "painter.setOpacity(1.0 - self._progress)" in transition_source
    assert "painter.drawPixmap(self.rect(), self._old_snapshot)" in transition_source
    assert "painter.setClipPath(" not in transition_source
    assert "QPainterPath" not in transition_source
    assert "self._paint_max_ms" in transition_source
    assert "WA_TransparentForMouseEvents" in transition_source
    assert "WA_TranslucentBackground" in transition_source
    assert "live_widgets=live_widgets" in ui_source
    assert "paint_theme_transition" in transition_source
    assert "widget.render(" not in transition_source
    assert "QWidget.RenderFlag.DrawWindowBackground" not in transition_source
    assert "paint_theme_transition" in transition_source
    pulse_source = (repository / "src/ui_/btn/pulse_button.py").read_text(encoding="utf-8")
    assert "def paint_theme_transition(self, painter, offset):" in pulse_source
    assert "def _paint_button_contents(self, painter):" in pulse_source
    assert "WA_StyledBackground, False" in pulse_source
    assert "duration_ms=300" in ui_source
    assert "def _prewarm_theme_stylesheets(self)" in ui_source
    assert "_THEME_STYLESHEET_CACHE" in ui_source




def test_statistics_page_is_reachable_from_proxy_traffic_and_uses_live_directional_counters():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    stats_source = (repository / "src/ui_/window/statistics_window.py").read_text(encoding="utf-8")
    proxy_source = (repository / "src" / "proxy.py").read_text(encoding="utf-8")

    assert "self.btn_statistics = QPushButton(" in home_source
    assert 'self.btn_statistics.setObjectName("statisticsLink")' in home_source
    assert "self.btn_statistics.clicked.connect(self.open_statistics_page)" in home_source
    assert "PAGE_STATISTICS = 5" in ui_source
    deferred_source = (repository / "src/ui_/window/mixins/deferred_pages.py").read_text(encoding="utf-8")
    assert "from ui_.window.statistics_window import StatisticsWindow" in deferred_source
    assert "self._show_page(self.PAGE_STATISTICS)" in ui_source
    assert "def _create_traffic_session_state(self)" in deferred_source
    assert "def get_traffic_direction_snapshot()" in proxy_source
    assert 'if direction in {"upload", "download"}' in proxy_source
    assert '("lifetime", "TOTAL TRAFFIC"' in stats_source
    assert '("upload", "UPLOADED"' in stats_source
    assert '("download", "DOWNLOADED"' in stats_source
    assert 'TrafficChart("rate"' in stats_source
    assert 'TrafficChart("volume"' in stats_source



def test_home_monthly_traffic_uses_calendar_month_and_statistics_keeps_lifetime_total():
    from datetime import datetime, timezone

    from ui_.window.i18n import translate_text
    from ui_.window.proxy_window import _monthly_traffic_bytes

    now = datetime(2026, 12, 2, 12, 30, tzinfo=timezone.utc)
    expected_start = int(datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc).timestamp())
    expected_end = int(now.timestamp()) + 1

    class _HistoryStore:
        def load_buckets(self, start, end, *, bucket_count):
            assert start == expected_start
            assert end == expected_end
            assert bucket_count == 1
            return [{"total_bytes": 12 * 1024**2}]

    assert _monthly_traffic_bytes(_HistoryStore(), now=now) == 12 * 1024**2
    assert translate_text("Monthly traffic  ·  12.50 MiB", "fa") == (
        "مصرف ماه جاری  ·  12.50 مگابایت"
    )

    repository = Path(__file__).resolve().parents[1]
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    stats_source = (repository / "src/ui_/window/statistics_window.py").read_text(encoding="utf-8")
    assert 'QLabel("Loading monthly traffic…")' in home_source
    assert "Worker(self._read_monthly_traffic_worker)" in home_source
    assert '("lifetime", "TOTAL TRAFFIC", "All-time total · persisted")' in stats_source
    assert "self.data_note" not in stats_source
    assert "statisticsNote" not in stats_source

def test_legacy_kill_switch_ui_and_tunnel_dependency_are_removed():
    repository = Path(__file__).resolve().parents[1]
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    tor_source = (repository / "src" / "tor.py").read_text(encoding="utf-8")
    tunnel_source = (repository / "src/torproxy/system_tunnel.py").read_text(encoding="utf-8")
    shell_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    deferred_pages_source = (
        repository / "src/ui_/window/mixins/deferred_pages.py"
    ).read_text(encoding="utf-8")

    assert "Kill Switch" not in settings_source
    assert "killSwitch" not in settings_source
    assert "KillSwitchManager" not in home_source
    assert "kill_switch_enabled" not in home_source
    assert "Kill Switch" not in home_source
    assert "isolate_in_cgroup=" not in tor_source
    assert "cgroup_callback=" not in tor_source
    assert "_enable_windows_wfp_tun_exception" not in tunnel_source
    assert "_apply_wfp_tun_exception" not in tunnel_source
    assert "Kill Switch" not in tunnel_source
    assert "systemTunnelCard" not in home_source
    assert "systemTunnelHint" in home_source
    # Deferred pages are imported only when requested; keep the tunnel
    # manager out of the eagerly loaded main-window module.
    assert "DeferredPagesMixin" in shell_source
    assert "TunnelManagerWindow" not in shell_source
    assert "from ui_.window.tunnel_window import TunnelManagerWindow" in deferred_pages_source
    assert "page = TunnelManagerWindow(self)" in deferred_pages_source
    assert '("Tunnel"' not in shell_source
    assert "updates_nav_button" in shell_source
    assert "self.page_nav_group.setExclusive(False)" in shell_source
    assert "self.page_nav_group.setExclusive(True)" in shell_source
    assert "def _show_tunnel_page(self)" in shell_source


def test_home_places_system_proxy_and_tunnel_controls_in_one_row():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert "service_controls_row = QHBoxLayout()" in source
    assert "service_controls_row.addWidget(proxy_controls, 1)" in source
    assert "service_controls_row.addWidget(self.system_tunnel_hint, 1)" in source
    assert "self.home_layout.addLayout(service_controls_row)" in source
    assert "self.home_layout.addWidget(self.system_tunnel_hint)" not in source
    assert "self.home_layout.addLayout(proxy_row)" not in source


def test_home_proxy_controls_hide_explanatory_copy_and_use_responsive_surfaces():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert "self.proxy_status_label.setVisible(False)" in source
    assert "proxy_controls_layout.addWidget(self.proxy_status_label)" not in source
    assert "QComboBox#systemProxyMode" in source
    assert 'proxy_controls = QWidget(self.home_content)' in source
    assert 'QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding' in source
    assert 'proxy_controls.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)' in source
    assert 'proxy_controls.setAutoFillBackground(False)' in source
    assert "QWidget#systemProxyControls {{\n                background: transparent; border: none;" in source
    assert "QFrame#systemProxyControls" not in source
    assert "QFrame#systemTunnelHint" in source
    assert 'QComboBox#systemProxyMode {{\n                min-height: 32px; padding: 0 26px 0 8px; border: 1px solid {border};\n                border-radius: 9px;' in source
    assert 'QComboBox#systemProxyMode[compact="true"] {{\n                min-height: 28px; padding: 0 24px 0 6px;' in source
    assert 'QComboBox#systemProxyMode::down-arrow {{ image: none; width: 0; height: 0; }}' in source
    assert 'QFrame#systemTunnelHint {{\n                background: {surface}; border: 1px solid {border}; border-radius: 9px;' in source

    responsive_start = source.index("    def _update_home_responsive_layout(")
    responsive_end = source.index("    def _apply_home_live_resize_update", responsive_start)
    responsive = source[responsive_start:responsive_end]

    # Wrapping is driven by width, not height-only compaction. This prevents
    # the hint from gaining a second line and stealing Connect's vertical space.
    assert "self.system_tunnel_hint_label.setWordWrap(compact_width)" in responsive
    assert "self.system_tunnel_hint_label.updateGeometry()" in responsive
    assert "self.system_tunnel_hint.updateGeometry()" in responsive
    assert "self._home_service_controls_layout.invalidate()" in responsive
    assert "self.home_layout.invalidate()" in responsive

    # Service controls remain content-driven instead of being clipped to a
    # height measured before the responsive layout and wrapping have settled.
    assert "self._home_proxy_controls.setMinimumHeight(0)" in responsive
    assert "self._home_proxy_controls.setMaximumHeight(16777215)" in responsive
    assert "self._home_proxy_controls.setSizePolicy(" in responsive
    assert "self.system_tunnel_hint.setMinimumHeight(0)" in responsive
    assert "self.system_tunnel_hint.setMaximumHeight(16777215)" in responsive
    assert "self.system_tunnel_hint.setSizePolicy(" in responsive
    assert "QSizePolicy.Policy.Preferred" in responsive
    assert "self.system_proxy_mode.setMinimumHeight(26 if dense_height else 32)" in responsive
    assert "self.system_proxy_mode.setMaximumHeight(16777215)" in responsive
    assert "self.system_proxy_mode.setSizePolicy(" in responsive
    assert "shared_service_control_height" not in responsive
    assert "self._home_proxy_controls.setFixedHeight(" not in responsive
    assert "self.system_tunnel_hint.setFixedHeight(" not in responsive
    assert "self.system_proxy_mode.setFixedHeight(" not in responsive


def test_home_tunnel_controls_start_and_stop_installed_engine_without_showing_manage():
    repository = Path(__file__).resolve().parents[1]
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    tunnel_source = (repository / "src/ui_/window/tunnel_window.py").read_text(encoding="utf-8")

    assert 'self.btn_system_tunnel_action = SystemTunnelActionButton("Start"' in home_source
    assert 'self.btn_system_tunnel_action.clicked.connect(self.toggle_system_tunnel)' in home_source
    assert 'self.btn_system_tunnel_manage.clicked.connect(self.open_tunnel_manager)' in home_source
    assert 'manage_button.setVisible(show_manage)' in home_source
    assert 'action_button.setVisible(show_action)' in home_source
    assert 'action_text = "Stop"' in home_source
    assert 'action_text = "Reconcile"' in home_source
    assert 'action_text = "Start"' in home_source
    assert 'def toggle_system_tunnel(self):' in home_source
    assert 'toggle_tunnel_from_home' in home_source
    assert 'def toggle_tunnel_from_home(self, requested_action: str | None = None) -> None:' in tunnel_source
    assert 'self.manager.installed_version' in tunnel_source
    assert 'self.versions_list.setCurrentItem(item)' in tunnel_source
    home_action = tunnel_source[
        tunnel_source.index("def toggle_tunnel_from_home"):
        tunnel_source.index("def toggle_tunnel(self)", tunnel_source.index("def toggle_tunnel_from_home"))
    ]
    assert "self._begin_tunnel_toggle(state, requested_action=action)" in home_action


def test_tunnel_manager_is_a_versioned_updates_page_with_explicit_network_routes():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    deferred_pages_source = (
        repository / "src/ui_/window/mixins/deferred_pages.py"
    ).read_text(encoding="utf-8")
    tunnel_source = (repository / "src/ui_/window/tunnel_window.py").read_text(encoding="utf-8")
    engine_source = (repository / "src/torproxy/system_tunnel.py").read_text(encoding="utf-8")

    assert "DeferredPagesMixin" in ui_source
    assert "TunnelManagerWindow(self)" in deferred_pages_source
    assert "updates_nav_button" in ui_source
    assert "bundles_update_action" in ui_source
    assert "tunnel_update_action" in ui_source
    assert "def _show_tunnel_page(self)" in ui_source
    assert 'QLabel("Available releases")' in tunnel_source
    assert "check_latest_release" in tunnel_source
    assert "upstream-unpinned" in tunnel_source
    assert 'self.versions_list.insertItem(0, item)' in tunnel_source
    assert 'item.setData(Qt.ItemDataRole.UserRole + 2, platform_asset)' in tunnel_source
    assert 'allow_unpinned=upstream_unpinned' in tunnel_source
    assert "Install newer upstream sing-box release?" in tunnel_source
    assert "Install selected version" in tunnel_source
    assert "_resolve_network_route" in tunnel_source
    assert "allow_direct=allow_direct" in tunnel_source
    assert 'session_options = {"allow_direct": allow_direct}' in engine_source
    assert "request_url=SING_BOX_RELEASES_API" in engine_source
    assert 'request_url=asset["url"]' in engine_source
    assert "create_session(proxy_url, **session_options)" in engine_source
    assert 'self.btn_test_connection = QPushButton("Test traffic")' in tunnel_source
    assert 'self.btn_test_connection.clicked.connect(self.test_tunnel_traffic)' in tunnel_source
    assert "def test_tunnel_traffic(self)" in tunnel_source
    assert "self.manager.test_connection" in tunnel_source
    assert "def test_connection(self, socks_port:" in engine_source
    assert 'result = self._invoke_helper("start")' in engine_source
    assert "_apply_wfp_tun_exception" not in engine_source


def test_bundle_manager_exposes_manual_import_and_tor_only_network_routing():
    repository = Path(__file__).resolve().parents[1]
    updater_source = (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")
    assert "QFileDialog.getOpenFileName" in updater_source
    assert "self.btn_import_bundle.clicked.connect(self.choose_local_bundle)" in updater_source
    assert 'tor_socks_proxy_url("127.0.0.1", port)' in updater_source
    assert "Allow direct bootstrap connection?" in updater_source
    assert 'if CONFIG["kill_switch_enabled"]:' not in updater_source
    assert "LOCAL · UNSIGNED" in updater_source



def test_bundle_source_url_is_copyable_in_the_existing_title_row_without_extra_height():
    repository = Path(__file__).resolve().parents[1]
    updater_source = (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")
    title_row_start = updater_source.index("title_row = QHBoxLayout()")
    title_row_end = updater_source.index("root.addLayout(title_row)", title_row_start)
    title_row = updater_source[title_row_start:title_row_end]
    assert "self.bundle_source_url = QLineEdit(TOR_BUNDLE_BASE_URL)" in title_row
    assert "self.bundle_source_url.setReadOnly(True)" in title_row
    assert "self.bundle_source_url.setFixedSize(272, 27)" in title_row
    assert "self.btn_copy_bundle_source.clicked.connect(self._copy_bundle_source_url)" in title_row
    assert "QApplication.clipboard().setText(TOR_BUNDLE_BASE_URL)" in updater_source
    assert "QLineEdit#bundleSourceUrl" in updater_source
    assert "QPushButton#copySourceButton" in updater_source


def test_developer_tor_scrolls_all_dashboard_content_beneath_fixed_hero():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")

    assert 'self.body_scroll.setObjectName("onionDeveloperBodyScroll")' in source
    assert "self.body_scroll.setWidgetResizable(True)" in source
    assert "root.addWidget(hero)" in source
    assert "root.addWidget(self.body_scroll, 1)" in source
    assert "self.body_layout.addWidget(runtime)" in source
    assert "self.body_layout.addWidget(traffic_summary)" in source
    assert "self.body_layout.addWidget(service_header_host)" in source
    assert "self.body_layout.addWidget(self.services_host)" in source
    assert "QScrollArea#onionServicesScroll" not in source


def test_developer_tor_reflows_controls_without_stretching_them(qt_app):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtWidgets import QBoxLayout, QFrame, QGridLayout, QHBoxLayout, QPushButton, QSizePolicy
    from ui_.window.onion_hosting_page import OnionHostingPage, _FlowLayout

    page = OnionHostingPage(SimpleNamespace())
    service = {
        "id": "responsive-test",
        "display_name": "Responsive Onion Service",
        "address": "a" * 56 + ".onion",
        "running": False,
        "access_mode": "public",
        "persistent": True,
        "onion_port": 80,
        "local_host": "127.0.0.1",
        "local_port": 8000,
    }
    card = page._service_card(service)
    page.services_layout.insertWidget(1, card)
    service_actions = card.layout().itemAt(card.layout().count() - 1).layout()

    try:
        assert page.body_scroll.horizontalScrollBarPolicy() == (
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        assert isinstance(page.runtime_header_layout, QBoxLayout)
        assert isinstance(page.runtime_actions_layout, QHBoxLayout)
        assert isinstance(page.hero_actions_layout, QHBoxLayout)
        assert isinstance(page.service_tools_layout, QHBoxLayout)
        assert not page.runtime_actions_layout.hasHeightForWidth()
        assert not page.service_tools_layout.hasHeightForWidth()
        assert page.runtime_actions_layout.parent().sizePolicy().verticalPolicy() == (
            QSizePolicy.Policy.Fixed
        )
        assert page.service_tools_layout.parent().sizePolicy().verticalPolicy() == (
            QSizePolicy.Policy.Fixed
        )
        assert isinstance(page.traffic_summary_layout, QGridLayout)
        assert isinstance(service_actions, _FlowLayout)
        assert isinstance(page.traffic_summary_card, QFrame)
        assert page.traffic_summary_card.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Fixed
        assert page.runtime_card.layout().contentsMargins().top() == 10
        assert not hasattr(page, "runtime_network")
        assert page.runtime_help_button.text() == "?"
        assert page.runtime_actions_layout is not page.runtime_header_layout
        assert page.services_count_label.sizePolicy().horizontalPolicy() == (
            QSizePolicy.Policy.Fixed
        )
        assert page.services_count_label.sizeHint().width() < 200
        assert page.start_runtime_button.text() == "Start"
        assert page.add_service_button.text() == "Create Onion Service"
        assert page.header_create_service_button.text() == "Create Onion Service"
        assert page.header_create_service_button is not page.add_service_button
        assert page.stop_runtime_button.text() == "Stop"
        assert page.runtime_logs_button.text() == "Logs"
        onion_source = (
            Path(__file__).resolve().parents[1] / "src/ui_/window/onion_hosting_page.py"
        ).read_text(encoding="utf-8")
        # The old shared FlowLayout actions row is gone. The two independent
        # horizontal toolbars each use a leading stretch to stay right-aligned.
        assert "        actions.addStretch(1)" not in onion_source
        assert "runtime_actions.addStretch(1)" in onion_source
        assert "service_tools.addStretch(1)" in onion_source
        assert isinstance(page._service_traffic_widgets["responsive-test"], dict)
        assert set(page._service_traffic_widgets["responsive-test"]) == {
            "incoming_bytes", "outgoing_bytes", "http_requests", "errors",
            "active_connections",
        }

        buttons = [
            page.start_runtime_button,
            page.stop_runtime_button,
            page.restart_runtime_button,
            page.runtime_logs_button,
            page.header_create_service_button,
            page.add_service_button,
            page.refresh_button,
            *[
                service_actions.itemAt(index).widget()
                for index in range(service_actions.count())
            ],
        ]
        assert all(isinstance(button, QPushButton) for button in buttons)
        assert all(
            button.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Fixed
            for button in buttons
        )
        assert all(
            button.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Fixed
            and button.minimumWidth() <= button.sizeHint().width() <= button.maximumWidth()
            for button in buttons
        )
        assert all(
            metric.size() == metric.minimumSize() == metric.maximumSize()
            and metric.width() == 124
            and metric.height() == 62
            for metric in page._global_traffic_metric_widgets
        )
        assert service_actions._alignment == "left"
        assert page.service_tools_layout.count() == 5
        assert page.service_tools_layout.stretch(0) == 1
        assert page.service_tools_layout.itemAt(3).widget() is page.add_service_button
        assert page.hero_actions_layout.count() == 3
        assert page.hero_actions_layout.itemAt(1).widget() is page.header_create_service_button
        assert page.hero_actions_layout.itemAt(2).widget() is page.settings_button
        assert page.runtime_actions_layout.count() == 6
        assert page.runtime_actions_layout.stretch(0) == 1

        service_actions.setGeometry(QRect(0, 0, 260, 220))
        narrow_rows = {
            service_actions.itemAt(index).geometry().top()
            for index in range(service_actions.count())
        }
        assert len(narrow_rows) > 1
        for row_y in narrow_rows:
            row_items = [
                service_actions.itemAt(index).geometry()
                for index in range(service_actions.count())
                if service_actions.itemAt(index).geometry().top() == row_y
            ]
            assert min(item.left() for item in row_items) == 0

        service_actions.setGeometry(QRect(0, 0, 1000, 220))
        wide_rows = {
            service_actions.itemAt(index).geometry().top()
            for index in range(service_actions.count())
        }
        assert len(wide_rows) == 1

        page._apply_responsive_layout(width=1200)
        assert page.service_header_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert page.service_header_layout.stretch(1) == 1
        assert page.service_tools_layout.stretch(0) == 1
        assert page.runtime_header_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert page.runtime_header_layout.stretch(1) == 1
        assert page.runtime_actions_layout.stretch(0) == 1
        assert page.start_runtime_button.text() == "Start"

        # At a typical scaled desktop viewport, the service toolbar still
        # fits alongside its heading instead of dropping to a spaced row.
        page._apply_responsive_layout(width=900)
        assert page.service_header_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert page.service_header_layout.stretch(1) == 1
        assert page.start_runtime_button.text() == "Start"
        assert page.service_search.width() == 132
        assert page.add_service_button.text() == "Create"
        assert page.header_create_service_button.text() == "Create Onion Service"
        assert page.hero_actions_layout.itemAt(1).widget() is page.header_create_service_button
        wide_summary_height = page.traffic_summary_card.minimumHeight()
        wide_positions = [
            page.traffic_summary_layout.getItemPosition(index)
            for index in range(page.traffic_summary_layout.count())
        ]
        assert len({row for row, _column, _row_span, _column_span in wide_positions}) == 2
        assert max(column for _row, column, _row_span, _column_span in wide_positions) == 2
        wide_tile_widths = {metric.width() for metric in page._global_traffic_metric_widgets}
        assert len(wide_tile_widths) == 1
        assert 124 < next(iter(wide_tile_widths)) <= 300
        assert wide_summary_height >= 62
        assert page.hero_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert page.runtime_details_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert page._responsive_card_layouts[0].direction() == (
            QBoxLayout.Direction.LeftToRight
        )

        page._apply_responsive_layout(width=760)
        assert page.service_header_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert page.service_header_layout.stretch(1) == 1
        assert page.runtime_header_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert page.runtime_header_layout.stretch(1) == 1
        assert page.start_runtime_button.text() == ""
        assert page.start_runtime_button.width() == 34
        assert page.header_create_service_button.text() == "Create Onion Service"
        assert page.add_service_button.text() == "Create"
        assert page.runtime_actions_layout.stretch(0) == 1
        page.runtime_actions_layout.setGeometry(QRect(0, 0, 620, 40))
        runtime_buttons = [
            page.runtime_actions_layout.itemAt(index).widget()
            for index in range(1, page.runtime_actions_layout.count())
        ]
        runtime_button_centers = {
            2 * button.geometry().top() + button.geometry().height()
            for button in runtime_buttons
        }
        # Help is intentionally smaller (28px) than the 32px action buttons;
        # native Qt styles can round its centered position by one pixel.
        assert max(runtime_button_centers) - min(runtime_button_centers) <= 2
        assert runtime_buttons[-1].geometry().right() == 619

        page._apply_responsive_layout(width=520)
        assert page.service_header_layout.direction() == QBoxLayout.Direction.TopToBottom
        assert page.runtime_header_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert page.runtime_title.text() == "TOR"
        assert not page.runtime_state.isHidden()
        assert page.start_runtime_button.text() == ""

        page._apply_responsive_layout(width=320)
        assert page.service_header_layout.direction() == QBoxLayout.Direction.TopToBottom
        assert page.service_header_layout.stretch(1) == 0
        assert page.runtime_header_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert page.runtime_header_layout.stretch(1) == 1
        assert page.start_runtime_button.text() == ""
        assert page.runtime_state.isHidden()
        assert page.runtime_title.text() == "TOR"
        assert page.header_create_service_button.text() == ""
        assert page.add_service_button.text() == ""
        narrow_summary_height = page.traffic_summary_card.minimumHeight()
        narrow_positions = [
            page.traffic_summary_layout.getItemPosition(index)
            for index in range(page.traffic_summary_layout.count())
        ]
        assert len({row for row, _column, _row_span, _column_span in narrow_positions}) == 3
        assert max(column for _row, column, _row_span, _column_span in narrow_positions) == 1
        assert narrow_summary_height > wide_summary_height
        assert page.runtime_metrics.maximumWidth() <= 276
        assert page.hero_layout.direction() == QBoxLayout.Direction.TopToBottom
        assert page.runtime_details_layout.direction() == QBoxLayout.Direction.TopToBottom
        assert page._responsive_card_layouts[0].direction() == (
            QBoxLayout.Direction.TopToBottom
        )
        assert page.body_host.minimumWidth() == 0
        assert page.services_host.minimumWidth() == 0
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()




def test_developer_tor_help_button_opens_a_popup_with_network_details(qt_app, monkeypatch):
    import ui_.window.onion_hosting_page as onion_page
    from ui_.window.onion_hosting_page import OnionHostingPage

    class FakeProxy:
        def _ensure_onion_hosting_manager(self):
            return SimpleNamespace()

    shown = []
    monkeypatch.setattr(
        onion_page.QMessageBox,
        "information",
        lambda parent, title, message: shown.append((parent, title, message)),
    )
    page = OnionHostingPage(FakeProxy())
    page._timer.stop()
    try:
        page.runtime_state.setText("READY")
        page.runtime_message.setText("Connected and accepting Onion Services")
        page.runtime_metrics.setText("Tor 0.4.x · 48 MiB · 00:12:03 · PID 123")
        page._runtime_network_summary = "Bridge mode · IPv4 enabled · SOCKS5 upstream"
        page.runtime_help_button.click()

        assert len(shown) == 1
        parent, title, message = shown[0]
        assert parent is page
        assert title == "Developer Tor help"
        assert "independent from Main Tor" in message
        assert "Bridge mode · IPv4 enabled · SOCKS5 upstream" in message
        assert "PID 123" in message
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()



def test_developer_onion_copy_button_has_timed_success_feedback():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")

    assert 'self._set_theme_icon(copy_url, "fa6s.copy", "copy")' in source
    assert "self.copy_address(value, button)" in source
    assert "onionCopyFeedbackTimer" in source
    assert 'icon_name, color = "fa6s.check", palette.success' in source


def test_bundle_and_tunnel_pages_reflow_and_scroll_when_narrow():
    repository = Path(__file__).resolve().parents[1]
    updater = (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")
    tunnel = (repository / "src/ui_/window/tunnel_window.py").read_text(encoding="utf-8")

    assert 'self.body_scroll.setObjectName("torBundlesBodyScroll")' in updater
    assert "self._columns_layout.setDirection(" in updater
    assert "self._apply_compact_button_label(self.btn_get_versions" in updater
    assert "self.updates_list.setMinimumHeight(145)" in updater
    assert 'self.body_scroll.setObjectName("systemTunnelBodyScroll")' in tunnel
    assert "self._content_layout.setDirection(" in tunnel
    assert "self._action_buttons_layout.setDirection(" in tunnel
    assert "self._apply_compact_button_label(button, compact)" in tunnel
    assert "self.versions_list.setMinimumHeight(155)" in tunnel


def test_failed_release_discovery_keeps_installed_bundles_available():
    repository = Path(__file__).resolve().parents[1]
    updater_source = (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")
    start = updater_source.index("def _on_release_discovery_error")
    end = updater_source.index("\n    def ", start + len("def _on_release_discovery_error"))
    error_handler = updater_source[start:end]
    assert "installed bundles are unchanged" in error_handler.lower()
    assert "self.list_tor_versions.clear()" not in error_handler
    assert 'logger.error("Tor release discovery failed: %s", error)' in error_handler
    assert "self._notify_if_page_inactive(" in error_handler
    assert "self._set_discovery_busy(False)" in error_handler
    assert "self._set_busy(False)" not in error_handler
    assert "self.progress_bar" not in error_handler



def test_bundle_source_tooltip_documents_official_archive_fallback():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")
    assert "archive.torproject.org/tor-package-archive/torbrowser/" in source
    assert "same explicitly selected network route" in source


def test_custom_tor_profile_editor_scrolls_advanced_options_without_growing_dialog(qt_app):
    pytest.importorskip("qtawesome")

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QScrollArea
    from ui_.window.tor_services_page import TorServiceEditorDialog

    dialog = TorServiceEditorDialog()
    try:
        assert isinstance(dialog.scroll_area, QScrollArea)
        assert dialog.scroll_area.widget() is dialog.scroll_content
        assert dialog.body_layout.count() == 1
        assert dialog.scroll_area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        assert dialog.scroll_area.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded

        # Mimic a shorter laptop display and expand the advanced controls.
        dialog.resize(620, 420)
        dialog._remember_preferred_size()
        dialog.show()
        qt_app.processEvents()
        dialog._toggle_network_options(True)
        qt_app.processEvents()

        assert dialog.height() == 420
        assert dialog.network_options_container.isVisible()
        assert dialog.scroll_area.verticalScrollBar().maximum() > 0
        assert dialog.footer.isVisible()
        assert dialog.footer.geometry().bottom() <= dialog.rect().bottom()
    finally:
        dialog.close()
        dialog.deleteLater()
        qt_app.processEvents()


def test_open_browser_dialog_lists_installed_browsers_and_filters_search(qt_app, tmp_path):
    pytest.importorskip("qtawesome")
    from PySide6.QtWidgets import QLabel
    from torproxy.browsers import Browser, BrowserInventoryStore
    from ui_.window.dialogs import _FramelessDialog
    from ui_.window.open_browser_dialog import OpenBrowserDialog

    chrome_path = tmp_path / "chrome"
    firefox_path = tmp_path / "firefox"
    chrome_path.write_text("browser", encoding="utf-8")
    firefox_path.write_text("browser", encoding="utf-8")
    if os.name != "nt":
        chrome_path.chmod(0o755)
        firefox_path.chmod(0o755)
    icon_path = tmp_path / "browser.svg"
    icon_path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
        '<circle cx="32" cy="32" r="28" fill="#287db5"/></svg>',
        encoding="utf-8",
    )

    class _FakeDetector:
        def detect(self):
            return [
                Browser("chrome", "Chrome", "chromium", str(chrome_path), icon=str(icon_path)),
                Browser("firefox", "Firefox", "firefox", str(firefox_path), icon=str(icon_path)),
            ]

        def register_custom(self, browser):
            return None

    class _FakeLauncher:
        def launch(self, browser, proxy_port, url=None):
            return 1234

    inventory = BrowserInventoryStore(tmp_path / "browser_inventory.sqlite3")
    inventory.replace_snapshot([
        Browser("chrome", "Chrome", "chromium", str(chrome_path), icon=str(icon_path)),
        Browser("firefox", "Firefox", "firefox", str(firefox_path), icon=str(icon_path)),
    ])
    dialog = OpenBrowserDialog(
        proxy_port=45555,
        detector=_FakeDetector(),
        launcher=_FakeLauncher(),
        inventory=inventory,
    )
    try:
        assert isinstance(dialog, _FramelessDialog)
        assert dialog.title_bar is not None
        assert len(dialog._cards) == 2
        assert dialog.start_page_input.text() == "https://check.torproject.org/"
        assert dialog.body_layout.spacing() <= 7
        assert dialog.body_layout.contentsMargins().top() <= 10
        assert dialog.notice.wordWrap() is False
        assert dialog.refresh_button.toolTip() == "Refresh installed browsers"
        assert dialog.findChild(QLabel, "dialogMessage") is None
        browser_icon = dialog.findChild(QLabel, "browserIconLabel")
        assert browser_icon is not None
        assert browser_icon.property("browserId") == "chrome"
        assert browser_icon.pixmap() is not None and not browser_icon.pixmap().isNull()
        endpoint = dialog.findChild(QLabel, "browserProxyEndpoint")
        assert endpoint is not None
        assert "127.0.0.1:45555" in endpoint.text()

        dialog._filter_cards("firefox")
        visibility = {
            name: card.isHidden()
            for card, name, _family, _browser in dialog._cards
        }
        assert visibility["chrome"] is True
        assert visibility["firefox"] is False
    finally:
        dialog.close()
        dialog.deleteLater()
        qt_app.processEvents()


def test_open_browser_dialog_shows_cache_then_scans_off_the_ui_thread(qt_app, tmp_path):
    import threading

    from PySide6.QtCore import QThreadPool
    from torproxy.browsers import Browser, BrowserInventoryStore
    from ui_.window.open_browser_dialog import OpenBrowserDialog

    cached_executable = tmp_path / "cached-browser"
    fresh_executable = tmp_path / "fresh-browser"
    for executable in (cached_executable, fresh_executable):
        executable.write_text("browser", encoding="utf-8")
        if os.name != "nt":
            executable.chmod(0o755)

    cached = Browser("cached", "Cached Browser", "chromium", str(cached_executable))
    fresh = Browser("fresh", "Fresh Browser", "firefox", str(fresh_executable))
    inventory = BrowserInventoryStore(tmp_path / "browser_inventory.sqlite3")
    inventory.upsert(cached)

    entered = threading.Event()
    release = threading.Event()
    scan_threads = []

    class _SlowDetector:
        def detect(self):
            scan_threads.append(threading.get_ident())
            entered.set()
            release.wait(4)
            return [fresh]

        def register_custom(self, browser):
            return None

    class _Launcher:
        def launch(self, browser, proxy_port, url=None):
            return 1234

    dialog = OpenBrowserDialog(
        proxy_port=45556,
        detector=_SlowDetector(),
        launcher=_Launcher(),
        inventory=inventory,
    )
    try:
        # The cache is rendered synchronously; the expensive detector has not run.
        assert [browser.id for browser in dialog.browsers] == ["cached"]
        assert len(dialog._cards) == 1
        assert scan_threads == []

        dialog.show()
        qt_app.processEvents()
        assert entered.wait(2)
        assert scan_threads[0] != threading.get_ident()
        assert dialog._scan_running is True
        assert not dialog.scan_spinner.isHidden()

        release.set()
        assert QThreadPool.globalInstance().waitForDone(4000)
        qt_app.processEvents()
        assert [browser.id for browser in dialog.browsers] == ["fresh"]
        assert [browser.id for browser in inventory.load()] == ["fresh"]
        assert dialog.scan_spinner.isHidden()
    finally:
        release.set()
        dialog.close()
        dialog.deleteLater()
        QThreadPool.globalInstance().waitForDone(4000)
        qt_app.processEvents()


def test_open_browser_removes_a_deleted_cached_executable_immediately(qt_app, tmp_path):
    import threading

    from PySide6.QtCore import QThreadPool
    from torproxy.browsers import Browser, BrowserInventoryStore
    from ui_.window.open_browser_dialog import OpenBrowserDialog

    executable = tmp_path / "removed-browser"
    executable.write_text("browser", encoding="utf-8")
    if os.name != "nt":
        executable.chmod(0o755)
    browser = Browser("removed", "Removed Browser", "chromium", str(executable))
    inventory = BrowserInventoryStore(tmp_path / "browser_inventory.sqlite3")
    inventory.upsert(browser)

    entered = threading.Event()
    release = threading.Event()

    class _SlowDetector:
        def detect(self):
            entered.set()
            release.wait(4)
            return []

        def register_custom(self, browser):
            return None

    class _Launcher:
        called = False

        def launch(self, browser, proxy_port, url=None):
            self.called = True
            raise AssertionError("A removed browser must not be launched")

    launcher = _Launcher()
    dialog = OpenBrowserDialog(
        proxy_port=45557,
        detector=_SlowDetector(),
        launcher=launcher,
        inventory=inventory,
    )
    try:
        dialog._start_scan()
        assert entered.wait(2)
        executable.unlink()

        dialog._launch(browser)

        assert launcher.called is False
        assert inventory.load() == []
        assert dialog.browsers == []
        assert "no longer installed" in dialog.notice.text()
    finally:
        release.set()
        dialog.close()
        dialog.deleteLater()
        QThreadPool.globalInstance().waitForDone(4000)
        qt_app.processEvents()


def test_sing_box_manager_uses_bundle_manager_visual_language_and_live_state_refresh():
    repository = Path(__file__).resolve().parents[1]
    tunnel_source = (repository / "src/ui_/window/tunnel_window.py").read_text(encoding="utf-8")
    bundle_source = (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")

    assert 'root.setContentsMargins(12, 7, 12, 8)' in tunnel_source
    assert 'title.setObjectName("pageTitle")' in tunnel_source
    assert 'self.release_panel.setObjectName("contentCard")' in tunnel_source
    assert 'self.versions_list.setObjectName("releaseList")' in tunnel_source
    assert 'self.btn_install.setObjectName("primaryButton")' in tunnel_source
    assert 'self.progress.setObjectName("bundleProgress")' in tunnel_source
    assert 'QLabel#pageTitle' in tunnel_source and 'QLabel#pageTitle' in bundle_source
    assert 'QFrame#infoCard, QFrame#contentCard' in tunnel_source
    assert 'QListWidget#releaseList' in tunnel_source and 'QListWidget#releaseList' in bundle_source
    assert 'QPushButton#primaryButton' in bundle_source
    assert 'self._state_refresh_timer.setInterval(2500)' in tunnel_source
    assert 'self._state_refresh_timer.timeout.connect(self._refresh_state)' in tunnel_source
    assert 'self.btn_start_stop.setIcon(qta.icon(action_icon' in tunnel_source
    assert 'self._refresh_state()' in tunnel_source


def test_advanced_settings_exposes_conservative_sing_box_recovery():
    repository = Path(__file__).resolve().parents[1]
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    tunnel_source = (repository / "src/torproxy/system_tunnel.py").read_text(encoding="utf-8")

    assert 'self._section_title("System tunnel recovery")' in settings_source
    assert 'QPushButton("Check / clean up", self)' in settings_source
    assert 'self.btn_tunnel_recovery.clicked.connect(self.cleanup_system_tunnel)' in settings_source
    assert 'QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No' in settings_source
    assert 'Worker(manager.cleanup_previous_session)' in settings_source
    assert 'def cleanup_previous_session(self)' in tunnel_source
    assert 'An untracked TUN adapter is never deleted or adopted' in tunnel_source
    assert 'self._tunnel_recovery_pool.start(worker)' in settings_source


def test_connect_preflight_reconciles_previous_sing_box_state_before_starting_tor():
    repository = Path(__file__).resolve().parents[1]
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    tunnel_source = (repository / "src/torproxy/system_tunnel.py").read_text(encoding="utf-8")

    preflight = home_source[home_source.index("def _check_ports_worker"):home_source.index("def _request_stop_services")]
    assert 'self.system_tunnel_manager.cleanup_previous_session()' in preflight
    assert "Tor was not started to avoid connecting while stale system routes may remain." in preflight
    assert 'tunnel_record_exists = tunnel_manager.process_state_path.exists()' in home_source
    assert 'tunnel_manager = self.system_tunnel_manager or SystemTunnelManager()' in home_source
    assert 'if tunnel_record_exists or tunnel_status.get("active")' in home_source
    assert 'def cleanup_previous_session(self)' in tunnel_source


def test_proxy_state_refreshes_the_tunnel_page_and_home_status():
    repository = Path(__file__).resolve().parents[1]
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    update = home_source[home_source.index("def _update_proxy_buttons"):home_source.index("def _update_tunnel_hint")]
    assert 'self._update_tunnel_hint()' in update
    assert 'refresh_tunnel_page = getattr(tunnel_page, "_refresh_state", None)' in update
    assert 'refresh_tunnel_page()' in update




def test_top_menu_tor_state_chip_uses_distinct_theme_aware_status_colors():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    chrome_source = (repository / "src/ui_/widgets/chrome.py").read_text(encoding="utf-8")
    status_start = chrome_source.index("class TopStatusButton")
    status_end = chrome_source.index("class TopMenuBar", status_start) if "class TopMenuBar" in chrome_source[status_start:] else len(chrome_source)
    status_class = chrome_source[status_start:status_end]
    shell_start = source.index("def _apply_shell_styles(self, mode=None):")
    shell_end = source.index("def _sync_tray_menu_theme", shell_start)
    shell = source[shell_start:shell_end]

    assert 'self.global_state.setProperty("torState", "initializing")' in source
    for state in ("ready", "bootstrapping", "starting", "stopping", "failed"):
        assert f'QPushButton#globalState[torState="{state}"]' in shell
    assert 'QWidget#menuBarCorner QPushButton#globalState[torState="ready"]' in shell
    assert 'QWidget#menuBarCorner QPushButton#globalState[torState="failed"]' in shell
    assert "def _set_global_state_display(self, status: str, state_key: str)" in source
    assert 'button.setProperty("torState", state_key)' in source
    assert "button.set_status_state(state_key)" in source
    assert '_SPINNER_STATES = frozenset({"starting", "bootstrapping"})' in status_class
    assert "self._spinner_timer.setInterval(self._SPINNER_INTERVAL_MS)" in status_class
    assert "system_animations_enabled_for_status()" in status_class
    assert '"ready": "Ready"' in status_class
    assert '"failed": "Failed"' in status_class

def test_global_status_chip_uses_language_aware_single_owner_renderer():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    i18n_source = (repository / "src/ui_/window/i18n.py").read_text(encoding="utf-8")
    start = ui_source.index("def _refresh_global_state_button_text")
    end = ui_source.index("def _set_global_state_display", start)
    renderer = ui_source[start:end]

    assert "get_language_manager()" in renderer
    assert "translate_text(source_text, language)" in renderer
    assert "button.setText(rendered_text)" in renderer
    assert "set_localized_text(button, source_text)" not in renderer
    assert 'if obj.objectName() == "globalState":' in i18n_source
    assert 'watched.objectName() == "globalState"' in i18n_source
    assert "The main window owns the localized caption" in i18n_source

def test_main_window_requests_native_rounded_corners_and_theme_border():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    geometry_source = (repository / "src/ui_/window/native_geometry.py").read_text(encoding="utf-8")

    assert "def _apply_native_window_corners(self, *, square_edges=None):" in source
    assert "if not IS_WINDOWS or not self.isVisible():" in source
    assert 'ctypes.WinDLL("dwmapi"' in source
    assert "_DWMWA_WINDOW_CORNER_PREFERENCE = 33" in geometry_source
    assert "_DWMWA_BORDER_COLOR = 34" in geometry_source
    assert "_DWMWA_COLOR_NONE = 0xFFFFFFFE" in geometry_source
    assert "# DWMWCP_DONOTROUND = 1; DWMWCP_ROUND = 2; DWMWCP_ROUNDSMALL = 3." in source
    assert "native_preference = 1  # DWMWCP_DONOTROUND" in source
    assert "native_preference = 2  # DWMWCP_ROUND" in source
    assert "native_preference = 0" not in source
    assert "border_none = ctypes.c_uint(_DWMWA_COLOR_NONE)" in source
    assert "QTimer.singleShot(0, self._apply_native_window_corners)" not in source
    corner_start = source.index("def _apply_native_window_corners(self, *, square_edges=None):")
    corner_end = source.index("def _screen_for_geometry", corner_start)
    assert "WA_TranslucentBackground" not in source[corner_start:corner_end]

def test_native_dwm_border_is_disabled_so_the_overlay_owns_the_configured_width():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    geometry_source = (repository / "src/ui_/window/native_geometry.py").read_text(encoding="utf-8")
    overlay_source = (repository / "src/ui_/widgets/overlays.py").read_text(encoding="utf-8")
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")

    assert "_DWMWA_COLOR_NONE = 0xFFFFFFFE" in geometry_source
    assert "border_none = ctypes.c_uint(_DWMWA_COLOR_NONE)" in source
    assert "overlay.set_border(" in source
    assert "self._border_width = width" in overlay_source
    assert "elif not self.isHidden():" in overlay_source
    assert "self.hide()" in overlay_source
    assert 'self.window_border_width_input.setRange(0, 8)' in settings


def test_native_resize_hit_width_scales_in_screen_coordinates_across_dpi(qt_app):
    from PySide6.QtCore import QPoint, QRect

    from ui import _HTTOPLEFT, _native_resize_border, _native_resize_hit_test

    # GetWindowRect and WM_NCHITTEST are compared in the same screen coordinate
    # space, so only the native resize band is scaled for a high-DPI window.
    bounds = QRect(-1920, -180, 2160, 1440)
    for scale in (1.0, 1.25, 1.5, 1.75, 2.0, 2.5):
        border = _native_resize_border(scale)
        inside_corner = QPoint(
            bounds.left() + border - 1,
            bounds.top() + border - 1,
        )
        outside_corner_band = QPoint(
            bounds.left() + border,
            bounds.top() + border,
        )
        assert _native_resize_hit_test(
            inside_corner, bounds, border=border
        ) == _HTTOPLEFT
        assert _native_resize_hit_test(
            outside_corner_band, bounds, border=border
        ) is None


def test_theme_changes_use_the_unified_window_frame_policy():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    assert "self._apply_window_frame_border(force_native=True)" in source
    assert "self._apply_native_window_corners(border)" not in source


def test_native_frame_policy_is_reapplied_after_theme_dpi_and_state_changes():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    geometry_source = (repository / "src/ui_/window/native_geometry.py").read_text(encoding="utf-8")

    assert "_DWMWA_BORDER_COLOR = 34" in geometry_source
    assert "self._apply_native_window_corners(square_edges=square_edges)" in source
    assert "self._apply_window_frame_border(force_native=True)" in source
    assert "self._native_snap_edge_tolerance(" in source
    assert "_apply_window_frame_border(force_native=True)" in source
    corner_start = source.index("def _apply_native_window_corners(self, *, square_edges=None):")
    corner_end = source.index("def _screen_for_geometry", corner_start)
    corner_method = source[corner_start:corner_end]
    assert "_DWMWA_WINDOW_CORNER_PREFERENCE" in corner_method
    assert "_DWMWA_BORDER_COLOR" in corner_method
    assert "_DWMWA_COLOR_NONE" in corner_method
    assert "do not multiply it by Qt's DPR" in corner_method


def test_tray_menu_uses_a_modern_theme_aware_floating_surface():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    overlays_source = (repository / "src/ui_/widgets/overlays.py").read_text(encoding="utf-8")

    assert "QWidgetAction" in source
    tray_frame_start = overlays_source.index("class TrayPopupFrame(QFrame):")
    tray_frame_end = overlays_source.index("class WindowFrameOverlay(QWidget):", tray_frame_start)
    tray_frame = overlays_source[tray_frame_start:tray_frame_end]
    assert 'self.setObjectName("trayContextMenu")' in tray_frame
    assert "WA_TranslucentBackground" in tray_frame
    assert "WA_NoSystemBackground" in tray_frame
    assert "painter.setBrush(self._surface_color)" in tray_frame
    assert "painter.drawPath(path)" in tray_frame
    assert "def set_surface_colors(self, surface: str, border: str)" in tray_frame
    theme_start = source.index("def _sync_tray_menu_theme(self, mode=None):")
    theme_end = source.index("def _theme_reveal_origin", theme_start)
    theme_sync = source[theme_start:theme_end]
    assert "p = desktop_palette(mode or CONFIG.get" in theme_sync
    assert "menu.set_surface_colors(surface, border)" in theme_sync
    assert "QFrame#trayContextMenu" in theme_sync
    assert "QMenu#trayContextMenu" not in theme_sync
    assert "background: transparent;" in theme_sync
    assert "QFrame#trayMenuSeparator" in theme_sync
    assert "QPushButton#trayPopupAction:hover" in theme_sync
    assert "border-radius: 14px;" in theme_sync
    assert "border-radius: 8px;" in theme_sync
    assert "proxy_icon_colors[proxy_mode]" in theme_sync
    assert '"set": p.success' in theme_sync
    assert '"unchanged": p.muted' in theme_sync
    assert '"clear": danger' in theme_sync
    assert '"fa6s.eye" if hidden else "fa6s.eye-slash"' in theme_sync
    assert '"set": "fa6s.link"' in theme_sync
    assert '"clear": "fa6s.link-slash"' in theme_sync
    assert 'qta.icon("fa6s.right-from-bracket", color=danger)' in theme_sync

    local_theme_start = source.index(
        "def _apply_local_theme_styles(self, mode, *, force: bool = False):"
    )
    local_theme_end = source.index("def _apply_visible_dialog_themes", local_theme_start)
    local_theme = source[local_theme_start:local_theme_end]
    assert "self._apply_shell_styles(mode)" in local_theme
    assert "self._ensure_visible_theme_pages(mode, force=force)" in local_theme
    assert "self._apply_visible_dialog_themes(mode)" in local_theme
    assert "self._sync_window_system_menu_theme(mode)" in local_theme
    assert "self._sync_tray_menu_theme(mode)" in local_theme

    visible_theme_start = source.index("def _ensure_visible_theme_pages(")
    visible_theme_end = source.index("def _apply_local_theme_styles(", visible_theme_start)
    visible_theme = source[visible_theme_start:visible_theme_end]
    assert "if page is None or not page.isVisible():" in visible_theme
    assert "self._ensure_page_theme(page, mode, force=force)" in visible_theme

def test_shortcut_row_icons_remain_transparent_over_the_hover_surface():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/shortcuts_window.py").read_text(encoding="utf-8")

    assert 'icon_label.setObjectName("shortcutsRowIcon")' in source
    assert (
        "QLabel#shortcutsRowIcon, QFrame#shortcutsRow:hover QLabel#shortcutsRowIcon "
        "{{ background: transparent; border: none; }}"
    ) in source
    assert "QFrame#shortcutsRow:hover {{ background: {hover}; }}" in source
    # A single grouped transparent rule covers both normal and hovered states.
    assert source.count("QLabel#shortcutsRowIcon") == 2


def test_tray_menu_uses_compact_vertical_spacing():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")

    assert "row_layout.setContentsMargins(2, 1, 2, 1)" in source
    assert "row_layout.setSpacing(4)" in source
    assert "proxy_section_layout.setContentsMargins(14, 3, 12, 0)" in source
    assert '"Hide window"' in source
    assert 'QAction("Exit", self)' in source

    theme_start = source.index("def _sync_tray_menu_theme(self, mode=None):")
    theme_end = source.index("def _theme_reveal_origin", theme_start)
    theme = source[theme_start:theme_end]
    assert "setContentsMargins(8, 8, 8, 8)" in source
    assert "padding: 0;" in theme
    assert "padding: 6px 9px;" in theme
    assert "max-height: 1px;" in theme


def test_open_browser_action_button_colors_follow_the_active_theme():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/open_browser_dialog.py").read_text(encoding="utf-8")
    dialogs_source = (repository / "src/ui_/window/dialogs.py").read_text(encoding="utf-8")

    assert "desktop_palette(CONFIG[\"mode\"]).accent" in source
    assert "self._colors[\"text\"]" in source
    assert "self._colors[\"panel\"]" in source
    assert "self._colors[\"border\"]" in source
    assert "_extra_styles()" in source
    assert "desktop_palette" in dialogs_source
    assert "#287db5" not in source
    assert "#eaf3fc" not in source

def test_disabled_home_action_text_uses_the_theme_muted_foreground():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert 'self.btn_open_browser.setObjectName("secondaryAction")' in source
    assert "self.btn_open_browser.setCheckable(True)" in source
    assert "self.btn_open_browser.setEnabled(False)" in source
    assert "QPushButton#secondaryAction:disabled {{" in source
    assert "color: {muted};" in source
    assert "p.muted" in source
    assert 'muted = "#aab4c1" if dark else "#667386"' not in source

def test_system_theme_detection_prefers_qt_platform_color_scheme(qt_app, monkeypatch):
    from PySide6.QtCore import Qt
    import ui_.window.theme as theme_module

    # Exercise Qt's platform scheme path on every CI OS. Windows has a separate,
    # higher-priority AppsUseLightTheme registry source, tested independently.
    monkeypatch.setattr(theme_module, "_windows_application_theme", lambda: "")

    class _StyleHints:
        def __init__(self, scheme):
            self._scheme = scheme

        def colorScheme(self):
            return self._scheme

    class _FakeApplication:
        def __init__(self, scheme):
            self._hints = _StyleHints(scheme)

        def styleHints(self):
            return self._hints

    assert theme_module.resolve_system_theme(_FakeApplication(Qt.ColorScheme.Dark)) == "dark"
    assert theme_module.resolve_system_theme(_FakeApplication(Qt.ColorScheme.Light)) == "light"


def test_windows_native_application_theme_overrides_qt_scheme(monkeypatch):
    from PySide6.QtCore import Qt
    import ui_.window.theme as theme_module

    class _StyleHints:
        def colorScheme(self):
            return Qt.ColorScheme.Light

    class _FakeApplication:
        def styleHints(self):
            return _StyleHints()

    monkeypatch.setattr(theme_module.sys, "platform", "win32")
    monkeypatch.setattr(theme_module, "_windows_application_theme", lambda: "dark")

    assert theme_module.resolve_system_theme(_FakeApplication()) == "dark"


def test_system_theme_detection_falls_back_to_platform_window_palette(qt_app, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette
    import ui_.window.theme as theme_module

    monkeypatch.setattr(theme_module, "_windows_application_theme", lambda: "")
    resolve_system_theme = theme_module.resolve_system_theme

    class _StyleHints:
        def colorScheme(self):
            return Qt.ColorScheme.Unknown

    class _FakeApplication:
        def __init__(self, window_color):
            self._palette = QPalette()
            self._palette.setColor(QPalette.ColorRole.Window, QColor(window_color))

        def styleHints(self):
            return _StyleHints()

        def palette(self):
            return self._palette

    assert resolve_system_theme(_FakeApplication("#202630")) == "dark"
    assert resolve_system_theme(_FakeApplication("#ffffff")) == "light"


def test_system_theme_selector_and_live_os_updates_are_wired_into_the_app():
    repository = Path(__file__).resolve().parents[1]
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    startup_source = (repository / "src/ui_/window/startup.py").read_text(encoding="utf-8")
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    main_source = (repository / "src" / "torproxy" / "application.py").read_text(encoding="utf-8")

    assert 'self.theme_mode_selector.setObjectName("themeModeSelector")' in settings_source
    assert 'button.setObjectName("themeModeOption")' in settings_source
    assert "System follows your desktop setting" in settings_source
    assert 'navigation_styles(p, "QPushButton#themeModeOption")' in settings_source
    assert 'CONFIG.get("theme_preference", "system") != "system"' in ui_source
    assert "resolve_system_theme(QApplication.instance())" in ui_source
    assert "self._system_theme_hints.colorSchemeChanged.connect(" in ui_source
    assert 'configuration.get("theme_preference", "system")' in startup_source
    assert "resolve_system_theme(application)" in startup_source
    assert "startup_context = resolve_startup_context(CONFIG, app)" in main_source
    assert main_source.index("resolve_startup_context(CONFIG, app)") < main_source.index("app.setStyleSheet")

def test_tunnel_download_icon_uses_the_same_foreground_as_its_button():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/tunnel_window.py").read_text(encoding="utf-8")
    init_source = source[source.index("def __init__"):source.index("def _populate_versions")]
    styles_start = source.index("def _apply_local_styles")
    styles_end = source.index("__all__")
    styles_source = source[styles_start:styles_end]

    assert 'self.btn_install.setObjectName("primaryButton")' in source
    assert 'QPushButton#primaryButton {{ font-weight: 650; color: {text}; }}' in source
    # The icon is assigned with a theme-derived color after the button exists.
    # Do not reference the local stylesheet variable from __init__.
    assert 'self.btn_install.setIcon' not in init_source
    assert 'self.btn_install.setIcon(qta.icon("fa6s.download", color=text))' in styles_source
    assert 'self.btn_install.setIcon(qta.icon("fa6s.download", color="#ffffff"))' not in source


def test_live_tor_log_viewport_uses_a_theme_appropriate_background():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/tor_log_dialog.py").read_text(encoding="utf-8")

    assert 'log_background = self._colors["panel"]' in source
    assert 'QTextEdit#torLogText {{' in source
    assert 'color: {self._colors["text"]}; background: {log_background};' in source
    assert 'background: #111820;' not in source

def test_transfer_volume_chart_maps_hovered_bars_to_directional_tooltip(qt_app):
    from ui_.window.statistics_window import TrafficChart

    chart = TrafficChart("volume")
    chart.resize(640, 260)
    chart.set_history(
        [
            {
                "timestamp": 1794272400,
                "total_bytes": 3072,
                "upload_bytes": 1024,
                "download_bytes": 2048,
            },
            {
                "timestamp": 1794276000,
                "total_bytes": 6144,
                "upload_bytes": 4096,
                "download_bytes": 2048,
            },
        ],
        7200,
    )
    try:
        first_bar = chart._volume_bar_rect(0)
        assert not first_bar.isEmpty()
        point = first_bar.center()
        assert chart._volume_bucket_index_at(point.x(), point.y()) == 0

        tooltip = chart._volume_tooltip(0)
        assert "Total: 3.00 KiB" in tooltip
        assert "Uploaded: 1.00 KiB" in tooltip
        assert "Downloaded: 2.00 KiB" in tooltip
        assert "–" in tooltip
    finally:
        chart.close()
        chart.deleteLater()
        qt_app.processEvents()


def test_statistics_transfer_volume_chart_displays_theme_aware_hover_tooltips():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/statistics_window.py").read_text(encoding="utf-8")

    assert "self.setMouseTracking(True)" in source
    assert "def _volume_bucket_index_at(self, x: float, y: float) -> int | None:" in source
    assert "def _volume_tooltip(self, index: int) -> str:" in source
    assert "QToolTip.showText(" in source
    assert "QToolTip.hideText()" in source
    assert "QToolTip {{ color: {text}; background: {surface};" in source
    assert "QToolTip.setPalette(tooltip_palette)" in source
    assert "QPalette.ColorRole.ToolTipBase" in source
    assert "QPalette.ColorRole.ToolTipText" in source
    assert '"timestamp": _safe_non_negative_int(bucket.get("timestamp", 0))' in source


def test_statistics_back_button_icon_tracks_the_active_theme_foreground():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/statistics_window.py").read_text(encoding="utf-8")
    styles_start = source.index("def _apply_theme_styles")
    styles_end = source.index("__all__")
    styles = source[styles_start:styles_end]

    assert 'self.back_button.setIcon(qta.icon("fa6s.arrow-left", color=text))' in styles
    assert "QPushButton#statisticsBackButton {{ color: {text};" in styles

def test_system_tunnel_recovery_warning_uses_the_module_logger():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/torproxy/system_tunnel.py").read_text(encoding="utf-8")

    assert "logger = logging.getLogger(__name__)" in source
    assert "logger.warning(" in source
    assert "LOGGER.warning(" not in source


def test_worker_routes_expected_system_tunnel_cancellation_without_error_logging(qt_app, caplog):
    from torproxy.system_tunnel import SystemTunnelCancelled
    from ui_.worker.worker import Worker

    def _cancel():
        raise SystemTunnelCancelled("Administrator approval was cancelled.")

    import logging

    caplog.set_level(logging.INFO, logger="ui_.worker.worker")
    worker = Worker(_cancel)
    cancelled = []
    failures = []
    worker.signals.cancelled.connect(cancelled.append)
    worker.signals.error.connect(failures.append)

    worker.run()

    assert cancelled == ["SystemTunnelCancelled: Administrator approval was cancelled."]
    assert failures == []
    assert "Background task cancelled" in caplog.text
    assert "Unexpected background task failure" not in caplog.text
    assert not [record for record in caplog.records if record.levelno >= 30]


def test_tunnel_page_handles_cancelled_uac_without_warning_or_error_log():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/tunnel_window.py").read_text(encoding="utf-8")

    assert "worker.signals.cancelled.connect(self._on_operation_cancelled)" in source
    assert "def _on_operation_cancelled(self, reason: str) -> None:" in source
    callback = source[source.index("def _on_operation_cancelled"):source.index("def _on_operation_failed")]
    assert 'level="info"' in callback
    assert "QMessageBox.warning" not in callback
    assert '"stop": "Stop cancelled' in callback
    assert "self._finish_operation()" in callback


def test_home_disconnect_preserves_uac_cancellation_and_restores_connected_state():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert "worker.signals.cancelled.connect(self._on_services_stop_cancelled)" in source
    assert "def _on_services_stop_cancelled(self, reason: str) -> None:" in source
    assert "except SystemTunnelCancelled:" in source
    callback = source[source.index("def _on_services_stop_cancelled"):source.index("def _on_services_stop_failed")]
    assert "self._stopping = False" in callback
    assert "self._set_connect_enabled(True)" in callback
    assert 'level="info"' in callback
    assert 'level="error"' not in callback
    assert "QMessageBox.warning" not in callback


def test_home_system_tunnel_action_icon_tracks_enabled_hover_and_theme_colors(qt_app):
    import ui_.window.proxy_window as home

    button = home.SystemTunnelActionButton()
    try:
        button.set_icon_name("fa6s.play")
        button.set_theme_colors(text="#253041", muted="#667386")
        assert button._icon_color == "#ffffff"

        button._set_hovered(True)
        assert button._icon_color == "#253041"

        button.setEnabled(False)
        assert button._icon_color == "#667386"

        button.setEnabled(True)
        assert button._icon_color == "#253041"

        button._set_hovered(False)
        assert button._icon_color == "#ffffff"
    finally:
        button.deleteLater()
        qt_app.processEvents()


def test_home_tunnel_action_uses_state_aware_icon_colors():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert "class SystemTunnelActionButton(QPushButton):" in source
    assert "def set_theme_colors(self, *, text: str, muted: str) -> None:" in source
    assert "def enterEvent(self, event):" in source
    assert "def leaveEvent(self, event):" in source
    assert "self.btn_system_tunnel_action.set_theme_colors(text=text, muted=muted)" in source
    assert "action_button.set_icon_name(action_icon)" in source
    assert 'action_button.setIcon(qta.icon(action_icon, color="#ffffff"))' not in source

def test_connection_preflight_treats_declined_tunnel_recovery_as_cancellation():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert "worker.signals.cancelled.connect(self._on_port_check_cancelled)" in source
    assert "except SystemTunnelCancelled:" in source
    callback_start = source.index("def _on_port_check_cancelled")
    callback_end = source.index("def _record_connection_failure", callback_start)
    callback = source[callback_start:callback_end]
    assert "self._connect_operation_busy = False" in callback
    assert "self._set_connect_enabled(True)" in callback
    assert 'level="info"' in callback
    assert 'level="error"' not in callback
    assert "CONNECTION CANCELLED" in callback

def test_settings_emergency_tunnel_cleanup_handles_declined_uac_as_cancellation():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")

    assert "worker.signals.cancelled.connect(self._on_tunnel_recovery_cancelled)" in source
    assert "def _on_tunnel_recovery_cancelled(self, reason: str):" in source
    callback = source[source.index("def _on_tunnel_recovery_cancelled"):source.index("def _on_tunnel_recovery_failed")]
    assert "self._finish_tunnel_recovery()" in callback
    assert "self._refresh_tunnel_views_after_recovery()" in callback
    assert 'level="info"' in callback
    assert 'level="error"' not in callback




def test_custom_titlebar_shows_high_resolution_app_icon_beside_title(qt_app):
    assert qt_app is not None
    from PySide6.QtWidgets import QMainWindow
    from ui_.window.custom_titlebar import CustomTitleBar

    class _TitleBarHost(QMainWindow):
        def hide_to_tray(self):
            self.hide()

    parent = _TitleBarHost()
    titlebar = CustomTitleBar(parent)
    logo = titlebar.app_icon
    pixmap = logo.pixmap()

    assert logo.objectName() == "customTitleBarAppIcon"
    assert pixmap is not None and not pixmap.isNull()
    assert titlebar.layout().indexOf(logo) < titlebar.layout().indexOf(titlebar.title)
    assert titlebar.layout().indexOf(titlebar.title) < titlebar.layout().indexOf(titlebar.window_controls)
    assert logo.width() == 24 and logo.height() == 24



def test_custom_titlebar_switches_to_the_connected_icon(qt_app):
    assert qt_app is not None
    from PySide6.QtWidgets import QMainWindow
    from ui_.window.custom_titlebar import CustomTitleBar

    class _TitleBarHost(QMainWindow):
        def hide_to_tray(self):
            self.hide()

    parent = _TitleBarHost()
    titlebar = CustomTitleBar(parent)
    try:
        assert not titlebar._source_app_icon.isNull()
        assert not titlebar._source_connected_app_icon.isNull()
        normal_image = titlebar.app_icon.pixmap().toImage().copy()

        titlebar.set_connected(True)
        connected_image = titlebar.app_icon.pixmap().toImage().copy()
        assert titlebar._connected is True
        assert connected_image != normal_image

        titlebar.set_connected(False)
        assert titlebar._connected is False
        assert titlebar.app_icon.pixmap().toImage() == normal_image
    finally:
        titlebar.deleteLater()
        parent.deleteLater()
        qt_app.processEvents()


def test_connection_state_selects_matching_tray_and_titlebar_assets(monkeypatch):
    from types import SimpleNamespace
    import ui

    class _TrayIcon:
        def setIcon(self, icon):
            self.icon = icon

    class _TitleBar:
        def set_connected(self, connected):
            self.connected = connected

    window = SimpleNamespace(
        _connection_icon_connected=None,
        tray_icon=_TrayIcon(),
        title_bar=_TitleBar(),
    )
    window.setWindowIcon = lambda icon: setattr(window, "window_icon", icon)
    monkeypatch.setattr(ui, "resource_path", lambda path: path)
    monkeypatch.setattr(ui, "QIcon", lambda path: path)

    monkeypatch.setattr(ui, "IS_WINDOWS", True)
    ui.Window._set_connection_icon_state(window, True)
    assert window.tray_icon.icon == "assets/icon-connected.ico"
    assert window.window_icon == "assets/icon-connected.ico"
    assert window.title_bar.connected is True
    ui.Window._set_connection_icon_state(window, False)
    assert window.tray_icon.icon == "assets/icon.ico"
    assert window.window_icon == "assets/icon.ico"
    assert window.title_bar.connected is False

    monkeypatch.setattr(ui, "IS_WINDOWS", False)
    ui.Window._set_connection_icon_state(window, True)
    assert window.tray_icon.icon == "assets/icon-connected.png"
    assert window.title_bar.connected is True


def test_updates_and_notifications_dropdowns_use_dedicated_modern_theme_styles():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")

    assert 'self.updates_menu.setObjectName("updatesMenu")' in source
    assert 'self.notifications_menu.setObjectName("notificationsMenu")' in source
    assert 'QWidget#updatesMenuHeader' in source
    assert 'QWidget#notificationsMenuHeader' in source
    assert 'QLabel#notificationCountBadge' in source
    assert 'QToolButton#notificationClearButton' in source
    assert 'QLabel#notificationDescription' in source
    assert 'QMenu#updatesMenu, QMenu#notificationsMenu' in source
    assert 'QMenu#updatesMenu::item:selected, QMenu#notificationsMenu::item:selected' in source
    assert 'def _rebuild_notifications_menu(self, mode=None):' in source
    assert 'self._rebuild_notifications_menu(mode)' in source
    assert 'self._rebuild_notifications_menu()' in source
    # Notification dismissal and the existing update shortcut remain connected.
    assert 'self.notification_clear_button.clicked.connect(self._clear_notifications)' in source
    assert 'self.bundles_update_action.setShortcut("Ctrl+U")' in source



def test_dropdown_header_copy_has_no_individual_background_or_border():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    start = source.index("/* Header copy should sit directly on the menu surface")
    end = source.index('QLabel#notificationCountBadge', start)
    header_styles = source[start:end]

    for selector in (
        "QLabel#updatesMenuEyebrow",
        "QLabel#updatesMenuSubtitle",
        "QLabel#notificationsMenuTitle",
        "QLabel#notificationsMenuSubtitle",
        "QLabel#notificationDescription",
    ):
        assert selector in header_styles
    assert "background: transparent;" in header_styles
    assert "border: none;" in header_styles
    assert "background: transparent;" in source[
        source.index("QWidget#updatesMenuHeader"):
        source.index("QLabel#updatesMenuEyebrow")
    ]


def test_native_maximize_event_forwarding_preserves_button_and_pressed_state():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    helper = source[
        source.index("def _forward_native_max_button_mouse_event"):
        source.index("def nativeEvent", source.index("def _forward_native_max_button_mouse_event"))
    ]

    assert "event_type, button, buttons" in helper
    assert "            button," in helper
    assert "            buttons," in helper
    assert "Qt.MouseButton.LeftButton" not in helper


def test_native_titlebar_hit_testing_uses_windows_snap_hit_code():
    from PySide6.QtCore import QPoint, QRect

    from ui import _HTCAPTION, _HTCLIENT, _HTMAXBUTTON, _native_titlebar_hit_test

    titlebar = QRect(0, 0, 500, 40)
    minimize = QRect(362, 0, 46, 40)
    maximize = QRect(408, 0, 46, 40)
    close = QRect(454, 0, 46, 40)

    assert _native_titlebar_hit_test(
        maximize.center(), titlebar, maximize, (minimize, close)
    ) == _HTMAXBUTTON
    assert _native_titlebar_hit_test(
        minimize.center(), titlebar, maximize, (minimize, close)
    ) == _HTCLIENT
    assert _native_titlebar_hit_test(
        close.center(), titlebar, maximize, (minimize, close)
    ) == _HTCLIENT
    assert _native_titlebar_hit_test(
        QPoint(120, 20), titlebar, maximize, (minimize, close)
    ) == _HTCAPTION


def test_custom_titlebar_leaves_snap_layouts_to_windows():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/custom_titlebar.py").read_text(encoding="utf-8")

    assert "QMenu" not in source
    assert "snap_menu" not in source
    assert "SNAP_LAYOUT_HOVER_DELAY_MS" not in source
    assert "self.btn_max.clicked.connect(self._toggle_maximized)" in source


def test_native_resize_hit_testing_covers_all_window_edges_and_corners(qt_app):
    from PySide6.QtCore import QPoint, QRect

    from ui import (
        _HTBOTTOM,
        _HTBOTTOMLEFT,
        _HTBOTTOMRIGHT,
        _HTLEFT,
        _HTRIGHT,
        _HTTOP,
        _HTTOPLEFT,
        _HTTOPRIGHT,
        _native_resize_hit_test,
    )

    bounds = QRect(0, 0, 500, 300)
    cases = (
        (QPoint(2, 150), _HTLEFT),
        (QPoint(497, 150), _HTRIGHT),
        (QPoint(250, 2), _HTTOP),
        (QPoint(250, 297), _HTBOTTOM),
        (QPoint(2, 2), _HTTOPLEFT),
        (QPoint(497, 2), _HTTOPRIGHT),
        (QPoint(2, 297), _HTBOTTOMLEFT),
        (QPoint(497, 297), _HTBOTTOMRIGHT),
    )

    for point, expected in cases:
        assert _native_resize_hit_test(point, bounds) == expected

    assert _native_resize_hit_test(QPoint(250, 150), bounds) is None
    assert _native_resize_hit_test(QPoint(510, 150), bounds) is None


def test_native_titlebar_hit_testing_enables_system_menu_without_stealing_maximize_clicks():
    from PySide6.QtCore import QPoint, QRect

    from ui import (
        _HTCAPTION,
        _HTCLIENT,
        _HTMAXBUTTON,
        _WS_OVERLAPPEDWINDOW,
        _WS_SYSMENU,
        _native_titlebar_hit_test,
    )

    titlebar = QRect(0, 0, 500, 40)
    minimize = QRect(362, 0, 46, 40)
    maximize = QRect(408, 0, 46, 40)
    close = QRect(454, 0, 46, 40)
    other_buttons = (minimize, close)

    # Windows receives HTMAXBUTTON, so it owns the Snap Layout hover delay and flyout.
    assert _native_titlebar_hit_test(
        maximize.center(), titlebar, maximize, other_buttons
    ) == _HTMAXBUTTON

    # Minimize and Close remain Qt client controls too.
    assert _native_titlebar_hit_test(
        minimize.center(), titlebar, maximize, other_buttons
    ) == _HTCLIENT
    assert _native_titlebar_hit_test(
        close.center(), titlebar, maximize, other_buttons
    ) == _HTCLIENT

    # Empty title-bar space remains caption area for drag and native system menu.
    assert _native_titlebar_hit_test(
        QPoint(200, 20), titlebar, maximize, other_buttons
    ) == _HTCAPTION
    assert _native_titlebar_hit_test(
        QPoint(200, 50), titlebar, maximize, other_buttons
    ) is None
    assert _WS_OVERLAPPEDWINDOW & _WS_SYSMENU


def test_clamp_window_rect_to_work_area_keeps_a_grabbable_strip_visible():
    from PySide6.QtCore import QRect

    from ui import _clamp_window_rect_to_work_area

    # A secondary monitor can have a negative X origin. Keep 88 px visible
    # without assuming the primary monitor starts at (0, 0).
    work_area = QRect(-1920, 0, 1920, 1040)
    window_rect = QRect(-3100, -180, 1080, 720)
    constrained = _clamp_window_rect_to_work_area(
        window_rect, work_area, visible_width=88, visible_titlebar=40
    )

    assert constrained.left() == work_area.left() - window_rect.width() + 88
    assert constrained.top() == work_area.top()
    assert constrained.width() == window_rect.width()
    assert constrained.height() == window_rect.height()

    # Moving below the work area keeps the title-bar strip reachable.
    below = QRect(-1600, 1300, 1080, 720)
    constrained_below = _clamp_window_rect_to_work_area(
        below, work_area, visible_width=88, visible_titlebar=40
    )
    assert constrained_below.top() == work_area.bottom() - 40 + 1


def test_native_main_window_style_restores_overlapped_windows_semantics():
    from ui import (
        _WS_CAPTION,
        _WS_OVERLAPPEDWINDOW,
        _WS_POPUP,
        _native_main_window_style,
    )

    unrelated_styles = 0x10000000 | 0x02000000  # WS_VISIBLE | WS_CLIPCHILDREN
    frameless_popup_style = _WS_POPUP | unrelated_styles

    normalized = _native_main_window_style(frameless_popup_style)

    assert normalized & _WS_POPUP == 0
    assert normalized & _WS_CAPTION == _WS_CAPTION
    assert normalized & _WS_OVERLAPPEDWINDOW == _WS_OVERLAPPEDWINDOW
    assert normalized & unrelated_styles == unrelated_styles
    assert _native_main_window_style(normalized) == normalized


def test_main_window_advertises_native_windows_snap_and_maximize_support():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    geometry_source = (repository / "src/ui_/window/native_geometry.py").read_text(encoding="utf-8")
    titlebar_source = (repository / "src/ui_/window/custom_titlebar.py").read_text(encoding="utf-8")

    assert "def _enable_native_snap_support(self):" in source
    assert "_WS_POPUP = 0x80000000" in geometry_source
    assert "_WS_CAPTION = 0x00C00000" in geometry_source
    assert "_WS_OVERLAPPEDWINDOW = (" in geometry_source
    assert "def _native_main_window_style(style):" in geometry_source
    assert "native_style = _native_main_window_style(style)" in source
    assert "if native_style != style:" in source
    assert "self.btn_min.clicked.connect(parent.showMinimized)" in titlebar_source
    assert "def _native_resize_hit_test(point, window_rect, border=8):" in geometry_source
    assert "def _native_resize_border(dpi_scale: float, logical_border: int = 8)" in geometry_source
    assert "resize_hit = _native_resize_hit_test(" in source
    assert "if not self.isMaximized() and not self.isFullScreen():" in source
    assert "_HTBOTTOMRIGHT = 17" in geometry_source
    assert "def nativeEvent(self, event_type, message):" in source
    assert "native_message.message == _WM_NCCALCSIZE" in source
    assert "native_message.message == _WM_NCHITTEST" in source
    assert "_HTMAXBUTTON = 9" in geometry_source
    assert "MapWindowPoints" in source
    assert "GetDpiForWindow" in source
    assert "self._native_get_window_rect = get_window_rect" in source
    assert "_native_resize_border(self._native_dpi_scale)" in source
    assert "QPoint(screen_point.x, screen_point.y)" in source
    assert "client_point = wintypes.POINT(screen_point.x, screen_point.y)" in source
    assert "_WM_NCLBUTTONDOWN = 0x00A1" in geometry_source
    assert "_WM_NCLBUTTONUP = 0x00A2" in geometry_source
    assert "self._forward_native_max_button_mouse_event(" in source
    assert "self._set_native_max_button_hovered(hit_test == _HTMAXBUTTON)" in source
    assert "QEvent.Type.MouseButtonPress" in source
    assert "QEvent.Type.MouseButtonRelease" in source
    assert "QEvent.Type.MouseMove" in source
    assert "QEvent.Type.Enter if hovered else QEvent.Type.Leave" in source
    assert "_WM_MOUSEMOVE = 0x0200" in geometry_source
    assert "_WM_LBUTTONUP = 0x0202" in geometry_source
    assert "_WM_CAPTURECHANGED = 0x0215" in geometry_source
    assert "SetCapture" in source and "ReleaseCapture" in source
    assert "_WM_MOVING = 0x0216" in geometry_source
    # WM_MOVING is handled only during an actual drag, never during the
    # WM_SIZING loop; keep this assertion aligned with the guarded branch.
    assert "native_message.message == _WM_MOVING" in source
    assert "and not self._native_size_loop_active" in source
    assert "if native_message.message == _WM_DPICHANGED:" in source
    assert "self._native_map_window_points = map_window_points" in source
    assert "ratio = self._native_dpi_scale" not in source
    assert "self._native_snap_edge_tolerance(scale)" in source
    assert "proxy_page.set_live_resize_active(True)" in source
    assert "proxy_page.set_live_resize_active(False)" in source
    assert "_WM_ENTERSIZEMOVE = 0x0231" in geometry_source
    assert "_WM_EXITSIZEMOVE = 0x0232" in geometry_source
    assert "self._native_move_loop_active = True" in source
    assert "_clamp_window_rect_to_work_area(" in source
    assert "MonitorFromRect" in source and "GetMonitorInfoW" in source
    assert "Native frame resize handles take priority around the outer" in source
    native_event_start = source.index("def nativeEvent(self, event_type, message):")
    native_event_end = source.index("def ", native_event_start + 5)
    native_event = source[native_event_start:native_event_end]
    native_resize_start = native_event.index("resize_bounds_available = False")
    native_resize_end = native_event.index("map_window_points = self._native_map_window_points", native_resize_start)
    native_resize_path = native_event[native_resize_start:native_resize_end]
    assert "get_window_rect(" in native_resize_path
    assert "QPoint(screen_point.x, screen_point.y)" in native_resize_path
    assert "_native_point_to_logical" not in native_resize_path
    assert native_event.index("_native_resize_hit_test(") < native_event.index("_native_titlebar_hit_test(")
    assert "Blank title-bar space remains native caption space." in source
    assert "return True, hit_test" in source
    assert "titlebar._sync_maximize_button()" in source
    assert "handle.startSystemMove()" in titlebar_source
    assert "self.parent_.showMaximized()" in titlebar_source

def test_listener_port_inputs_are_editable_only_when_fixed_is_checked():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/setting_window.py").read_text(
        encoding="utf-8"
    )

    initialize = source[
        source.index("def initialize_second_page"):
        source.index("def sync_listener_ports")
    ]
    handler = source[
        source.index("def check_port_changed"):
        source.index("# ---------- other helpers ----------")
    ]

    # On startup, automatic ports are display-only; Fixed ports can be edited.
    assert "inp_port.setEnabled(enabled_initial)" in initialize
    assert "inp_port.setEnabled(True)" not in initialize

    # Toggling Fixed must persist the preference before changing editability.
    save_preference = handler.index('CONFIG[port + "_checked"] = enabled')
    set_editability = handler.index("inp_port.setEnabled(enabled)")
    assert save_preference < set_editability
    assert 'previous_fixed = bool(CONFIG[port + "_checked"])' in handler
    assert "checkbox.setChecked(previous_fixed)" in handler



def test_settings_exposes_isolated_tor_profiles_and_parallel_bridge_workers():
    repository = Path(__file__).resolve().parents[1]
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    services_source = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")
    proxy_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    tor_source = (repository / "src" / "tor.py").read_text(encoding="utf-8")

    assert "from ui_.window.tor_services_page import TorServicesSettingsPage" in settings_source
    assert "TorServicesSettingsPage(self, app_window=self._parent)" in settings_source
    assert "def initialize_tor_page(self):" in settings_source
    assert "self.services_page_layout.addWidget(self.tor_services_panel)" in settings_source
    assert "class TorServicesSettingsPage" in services_source
    assert '"Concurrent bridge probes"' in services_source
    assert '"Concurrent service operations"' in services_source
    assert "def add_service(self)" in services_source
    assert "def start_all(self)" in services_source
    assert "def stop_all(self)" in services_source
    assert "def _build_tor_service_settings(self, profile: dict)" in proxy_source
    assert "pool.stop_all()" in proxy_source
    assert '"bridge_probe_workers"' in tor_source and "DEFAULT_MAX_WORKERS" in tor_source

def test_settings_expose_default_enabled_http_proxy_and_connectivity_diagnostic():
    repository = Path(__file__).resolve().parents[1]
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    config = (repository / "src" / "config.py").read_text(encoding="utf-8")
    assert '"http_proxy_enabled": True' in config
    assert 'self.chk_http_proxy_enabled = ThemeAwareCheckBox("Enable local HTTP proxy", self)' in settings
    assert 'self.btn_test_http_connect = QPushButton("Test HTTP CONNECT", self)' in settings
    assert "def test_http_connect(self)" in settings



def test_tor_service_settings_display_real_network_health_and_gateway_load():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")
    assert "def _service_health_text(status: dict)" in source
    assert '"Tor egress verified"' in source
    assert '"NO TOR EGRESS"' in source
    assert "def _refresh_live_service_health(self)" in source
    assert "active_connections" in source
    assert "max_sessions" in source



def test_tor_service_status_refresh_keeps_start_stop_actions_in_sync():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")
    assert "self._service_start_buttons: dict[str, QPushButton]" in source
    assert "self._service_stop_buttons: dict[str, QPushButton]" in source
    assert 'manager_state == "stopped" and not is_busy' in source
    assert 'manager_state == "failed"' in source
    assert "PROCESS EXITED · STOP TO RECONCILE" in source


def test_disconnect_shutdown_keeps_tor_alive_when_http_listener_is_still_owned():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    assert "http_proxy_blocks_tor_shutdown = False" in source
    assert "if self.tor and not http_proxy_blocks_tor_shutdown:" in source
    assert "Tor was deliberately kept running" in source



def test_tor_tools_use_top_navigation_without_home_or_back_buttons():
    repository = Path(__file__).resolve().parents[1]
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    deferred_pages_source = (
        repository / "src/ui_/window/mixins/deferred_pages.py"
    ).read_text(encoding="utf-8")
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    custom_page_source = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")
    developer_page_source = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")

    assert "Developer Tor" in ui_source and "Custom Tor" in ui_source
    assert "def _show_custom_tor(self)" in ui_source
    assert "def _show_developer_tor(self)" in ui_source
    assert 'QPushButton("Custom Tor"' not in home_source
    assert 'QPushButton("Developer Tor"' not in home_source
    assert "self.btn_custom_tor" not in home_source
    assert "self.btn_developer_tor" not in home_source
    assert "Back to Home" not in custom_page_source
    assert "Back to Home" not in developer_page_source
    assert "def _go_home(" not in custom_page_source
    assert "def _back_home(" not in developer_page_source
    assert "DeferredPagesMixin" in ui_source
    assert "TorServicesPage(self, app_window=self, management_only=True)" in deferred_pages_source
    assert "TorServicesSettingsPage(self, app_window=self._parent)" in settings_source
    assert "def refresh_health(self)" in custom_page_source
    assert "QFrame#customTorHero" in custom_page_source
    assert "QFrame#onionPageHero" in developer_page_source
    assert "def refresh_dashboard(self)" in developer_page_source


def test_developer_and_custom_tor_pages_use_compact_consistent_surfaces():
    repository = Path(__file__).resolve().parents[1]
    developer = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")
    custom = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")

    # Both pages share the same compact page insets and 12px outer-card radius.
    assert "root.setContentsMargins(20, 12, 20, 12)" in developer
    assert "root_layout.setContentsMargins(20, 12, 20, 12)" in custom
    assert "border-radius: 12px" in developer
    assert "border-radius: 12px" in custom
    assert "border-radius: 16px" not in developer
    assert "border-radius: 16px" not in custom

    # Compact title rows and controls replace the oversized 54px icon headers.
    assert "setFixedSize(34, 34)" in developer
    assert "setFixedSize(34, 34)" in custom
    assert "setMinimumHeight(32)" in developer
    assert "self._management_hero_layout.addLayout(actions)" in custom
    assert "QPushButton#settingsActionButton, QPushButton#customTorPrimaryButton" in custom


def test_custom_tor_outer_surface_matches_empty_state_corner_radius(qt_app, monkeypatch):
    from PySide6.QtWidgets import QFrame, QScrollArea
    from ui_.window.tor_services_page import TorServicesPage

    page = TorServicesPage(management_only=True)
    try:
        monkeypatch.setattr(page, "_profiles", lambda: [])
        page.refresh_services()
        empty_state = page._service_cards_layout.itemAt(0).widget()

        assert isinstance(page.scroll_area, QScrollArea)
        assert page.scroll_area.objectName() == "customTorScrollArea"
        assert page.scroll_area.frameShape() == QFrame.Shape.NoFrame
        assert empty_state.objectName() == "customTorEmptyState"
        assert page.content_layout.contentsMargins().left() == 12
        assert page.content_layout.contentsMargins().top() == 10

        stylesheet = page.styleSheet()
        assert "QScrollArea#customTorScrollArea" in stylesheet
        assert "border-radius: 12px" in stylesheet
        assert "QFrame#customTorEmptyState" in stylesheet
        assert "border-radius: 12px" in stylesheet
        assert "background: transparent;" in stylesheet
    finally:
        page.deleteLater()
        qt_app.processEvents()


def test_custom_tor_stop_is_available_before_queued_start_reaches_bootstrap(qt_app, monkeypatch):
    from PySide6.QtWidgets import QPushButton
    from ui_.window.tor_services_page import TorServicesPage

    page = TorServicesPage(management_only=True)
    service = {
        "id": "queued-start",
        "display_name": "Queued start",
        "socks_port": 27250,
        "control_port": 27251,
        "dns_port": None,
    }
    try:
        # The manager still says stopped, but a queued Start must expose Stop.
        monkeypatch.setattr(page, "_pool", lambda **_kwargs: object())
        page._busy_services.add(service["id"])
        card = page._create_service_card(service, "stopped", {}, "")
        buttons = {button.text(): button for button in card.findChildren(QPushButton)}
        assert buttons["Stop"].isEnabled() is True
        assert buttons["Start"].isEnabled() is False
        card.deleteLater()

        # While graceful Stop is pending, Force Stop can escalate but actions
        # that could race with cleanup remain disabled.
        page._busy_services.clear()
        page._pending_stops.add(service["id"])
        card = page._create_service_card(service, "stopped", {}, "")
        buttons = {button.text(): button for button in card.findChildren(QPushButton)}
        assert buttons["Start"].isEnabled() is False
        assert buttons["Stop"].isEnabled() is False
        assert buttons["Force stop"].isEnabled() is True
        assert buttons["Edit"].isEnabled() is False
        assert buttons["Remove"].isEnabled() is False
        card.deleteLater()
    finally:
        page.deleteLater()
        qt_app.processEvents()


def test_custom_tor_cancelled_start_releases_busy_state_and_restores_actions(qt_app, monkeypatch):
    from ui_.window.tor_services_page import TorServicesPage

    page = TorServicesPage(management_only=True)
    try:
        monkeypatch.setattr(page, "_profiles", lambda: [])
        page._workers["queued-start"] = object()
        page._busy_services.add("queued-start")

        page._on_operation_cancelled(
            "queued-start",
            "TorManagerError: startup was cancelled by Stop.",
        )

        assert "queued-start" not in page._workers
        assert "queued-start" not in page._busy_services
        assert page.btn_add.isEnabled()
        assert page.btn_start_all.isEnabled()
    finally:
        page.deleteLater()
        qt_app.processEvents()


def test_custom_tor_supports_startup_cancellation_force_stop_and_live_logs():
    repository = Path(__file__).resolve().parents[1]
    page = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")
    pool = (repository / "src/torproxy/service_pool.py").read_text(encoding="utf-8")
    manager = (repository / "src/torproxy/tor_manager.py").read_text(encoding="utf-8")

    assert "stop_button.setEnabled(bool(pool) and can_stop" in page
    assert 'QPushButton("Force stop"' in page
    assert "_service_force_stop_buttons" in page
    assert "self._stop_thread_pool = QThreadPool(self)" in page
    assert "self._stop_thread_pool.start(worker)" in page
    assert "TorLogDialog(self, path, manager=manager).exec()" in page
    assert "manager._start_cancel_event = entry.start_cancel_event" in pool
    assert "entry.start_cancel_event.set()" in pool
    assert "def force_stop_service(self, service_id: str)" in pool
    assert "pool.start_all(expected_generations=start_generations)" in page
    assert "worker.signals.cancelled.connect(" in page
    assert "def _on_operation_cancelled(" in page
    assert "def force_stop(self) -> None:" in manager
    assert "process.kill()" in manager


def test_custom_tor_profile_updates_are_persisted_atomically_and_exit_stops_services():
    repository = Path(__file__).resolve().parents[1]
    page = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")
    proxy = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    pool = (repository / "src/torproxy/service_pool.py").read_text(encoding="utf-8")

    assert 'CONFIG.update_many({"tor_services": updated})' in page
    assert 'getattr(self._parent, "_closing", False)' in proxy
    exit_cleanup = proxy[
        proxy.index("    def _stop_independent_tor_runtimes_worker("):
        proxy.index("    def _on_application_exit_tor_cleanup_finished(")
    ]
    assert "pool.stop_all()" in exit_cleanup
    assert "pool.close()" in exit_cleanup
    assert "def stop_all(self, service_ids" in pool
    assert "already_stopping" in pool



def test_numeric_spinboxes_ignore_mouse_wheel_events(qt_app):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from ui_.window.numeric_controls import NoWheelDoubleSpinBox, NoWheelSpinBox

    for spin, initial in ((NoWheelSpinBox(), 42), (NoWheelDoubleSpinBox(), 4.2)):
        spin.setRange(0, 100)
        spin.setValue(initial)
        spin.show()
        spin.setFocus()
        qt_app.processEvents()
        event = QWheelEvent(
            QPointF(4, 4),
            QPointF(4, 4),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )
        qt_app.sendEvent(spin, event)
        qt_app.processEvents()
        assert spin.value() == initial
        assert not event.isAccepted()
        spin.close()


def test_custom_tor_editor_offers_and_persists_installed_bundle_version(qt_app, monkeypatch):
    pytest.importorskip("qtawesome")
    import ui_.window.tor_services_page as services_page

    monkeypatch.setattr(
        services_page,
        "get_verified_bundle_inventory",
        lambda: [
            {"version": "16.0", "path": "/verified/tor-expert-bundle-windows-x86_64-16.0", "source": "user"},
            {"version": "15.0.26", "path": "/verified/tor-expert-bundle-windows-x86_64-15.0.26", "source": "packaged"},
        ],
    )
    dialog = services_page.TorServiceEditorDialog({"id": "work", "display_name": "Work"})
    try:
        assert dialog.inp_tor_bundle.findData("16.0") >= 0
        assert dialog.inp_tor_bundle.findData("15.0.26") >= 0
        dialog.inp_tor_bundle.setCurrentIndex(dialog.inp_tor_bundle.findData("16.0"))
        profile = dialog._validated_profile()
        assert profile["tor_bundle_version"] == "16.0"
    finally:
        dialog.close()
        dialog.deleteLater()
        qt_app.processEvents()


def test_all_numeric_qt_inputs_use_no_wheel_spinbox_controls():
    import re

    repository = Path(__file__).resolve().parents[1]
    for relative in ("src/ui_/window/tor_services_page.py", "src/ui_/window/onion_hosting_page.py"):
        source = (repository / relative).read_text(encoding="utf-8")
        assert not re.search(r"(?<!NoWheel)QSpinBox\s*\(", source)
        assert "NoWheelSpinBox(" in source



def test_home_connected_feedback_only_changes_on_aggregate_ready_edges():
    from ui_.window.proxy_window import ProxyWindow

    class FakeButton:
        def __init__(self):
            self.transitions = []

        def set_connected(self, connected):
            self.transitions.append(bool(connected))

    class FakeParent:
        def __init__(self):
            self.in_app_notifications = []

        def notify_user(self, title, message, level="info"):
            self.in_app_notifications.append((title, message, level))

        def isHidden(self):
            return False

        def isMinimized(self):
            return False

    class FakeHome:
        connected = False
        connect_btn = FakeButton()

        def __init__(self):
            self._parent = FakeParent()
            self.proxy_mode_apply_count = 0

        def _apply_system_proxy_mode(self):
            self.proxy_mode_apply_count += 1

        def _notify_in_app(self, title, message, level="info"):
            return ProxyWindow._notify_in_app(self, title, message, level)

    home = FakeHome()

    assert ProxyWindow._set_home_connected_feedback(home, True) is True
    # Repeated pool reports, and a worker going down while another stays up,
    # must not add duplicate success notifications.
    assert ProxyWindow._set_home_connected_feedback(home, True) is False
    assert ProxyWindow._set_home_connected_feedback(home, True) is False
    assert home.connect_btn.transitions == [True]
    assert home.proxy_mode_apply_count == 1
    assert home._parent.in_app_notifications == [
        ("Connected to Tor", "Tor is connected and ready.", "info")
    ]

    # Only a complete outage changes the aggregate state; first recovery
    # produces exactly one additional success notification, not one per worker.
    assert ProxyWindow._set_home_connected_feedback(home, False) is True
    assert ProxyWindow._set_home_connected_feedback(home, False) is False
    assert ProxyWindow._set_home_connected_feedback(home, True) is True
    assert home.connect_btn.transitions == [True, False, True]
    assert home.proxy_mode_apply_count == 2
    assert len(home._parent.in_app_notifications) == 2


def test_manual_set_proxy_policy_runs_after_verified_connection(monkeypatch):
    import ui_.window.proxy_window as proxy_module
    from ui_.window.proxy_window import ProxyWindow

    calls = []
    home = SimpleNamespace(
        set_proxy_clicked=lambda *, automatic=False: calls.append(("set", automatic)),
        _update_proxy_mode_status=lambda: calls.append(("status",)),
    )

    monkeypatch.setattr(
        proxy_module,
        "CONFIG",
        {"system_proxy_auto": False, "system_proxy_mode": "set"},
    )
    ProxyWindow._apply_system_proxy_mode(home)
    assert calls == [("set", False)]

    calls.clear()
    monkeypatch.setattr(
        proxy_module,
        "CONFIG",
        {"system_proxy_auto": False, "system_proxy_mode": "unchanged"},
    )
    ProxyWindow._apply_system_proxy_mode(home)
    assert calls == [("status",)]

    calls.clear()
    monkeypatch.setattr(
        proxy_module,
        "CONFIG",
        {"system_proxy_auto": True, "system_proxy_mode": "set"},
    )
    ProxyWindow._apply_system_proxy_mode(home)
    assert calls == [("set", True)]


def test_connect_action_adds_one_in_app_start_notification():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    toggle_start = source[source.index("    def _toggle(self):"):source.index("    def _on_port_check_cancelled", source.index("    def _toggle(self):"))]

    assert 'self._notify_in_app(' in toggle_start
    assert '"Connecting to Tor"' in toggle_start
    assert '"TorProxy is preparing the Tor connection."' in toggle_start
    assert toggle_start.index('self._notify_in_app(') < toggle_start.index('self.thread_pool.start(worker)')


def test_tor_connection_notifications_have_persian_translations():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/i18n.py").read_text(encoding="utf-8")
    for value in (
        '"Connecting to Tor":',
        '"TorProxy is preparing the Tor connection.":',
        '"Connected to Tor":',
        '"Tor is connected and ready.":',
    ):
        assert value in source


def test_listener_port_changes_update_all_runtime_aliases_when_stopped():
    from types import SimpleNamespace
    from ui_.window.proxy_window import ProxyWindow

    refreshed = []
    home = SimpleNamespace(
        listener_ports={
            "proxy_port": 18080,
            "tor_port": 19050,
            "control_port": 19051,
            "dns_port": 19052,
        },
        running=False,
        connected=False,
        _connect_operation_busy=False,
        _core_preparation_busy=False,
        _stopping=False,
        _pending_listener_ports={},
        _home_lan_ipv4=None,
        proxy=SimpleNamespace(port=18080, tor_socks_port=19050),
        tor=SimpleNamespace(
            socks_port=19050,
            contorl_port=19051,
            control_port=19051,
            dns_port=19052,
        ),
        _refresh_home_endpoint_display=lambda **kwargs: refreshed.append(kwargs),
    )

    assert ProxyWindow.set_port(home, "tor_port", 19060) is True
    assert home.listener_ports["tor_port"] == 19060
    assert home.tor_socks_port == home.tor.socks_port == home.proxy.tor_socks_port == 19060
    assert home.proxy.port == 18080
    assert refreshed == [{"resolve_lan_ip": False, "lan_ip": None}]

    assert ProxyWindow.set_port(home, "proxy_port", 18081) is True
    assert home.proxy_port == home.proxy.port == 18081


def test_listener_port_changes_are_deferred_until_active_services_stop():
    from types import SimpleNamespace
    from ui_.window.proxy_window import ProxyWindow

    refreshed = []
    home = SimpleNamespace(
        listener_ports={
            "proxy_port": 18080,
            "tor_port": 19050,
            "control_port": 19051,
            "dns_port": 19052,
        },
        running=True,
        connected=True,
        _connect_operation_busy=False,
        _core_preparation_busy=False,
        _stopping=False,
        _pending_listener_ports={},
        _home_lan_ipv4=None,
        proxy=SimpleNamespace(port=18080, tor_socks_port=19050),
        tor=SimpleNamespace(
            socks_port=19050,
            contorl_port=19051,
            control_port=19051,
            dns_port=19052,
        ),
        _refresh_home_endpoint_display=lambda **kwargs: refreshed.append(kwargs),
    )

    assert ProxyWindow.set_port(home, "tor_port", 19060) is False
    assert home.listener_ports["tor_port"] == 19050
    assert home.tor.socks_port == 19050
    assert home._pending_listener_ports == {"tor_port": 19060}

    home.running = False
    home.connected = False
    home.set_port = lambda port, value: ProxyWindow.set_port(home, port, value)
    ProxyWindow._apply_pending_listener_ports(home)
    assert home.listener_ports["tor_port"] == 19060
    assert home.tor.socks_port == 19060
    assert home._pending_listener_ports == {}
    assert len(refreshed) == 1


def test_open_custom_tor_settings_icon_tracks_light_and_dark_theme(qt_app, monkeypatch):
    pytest.importorskip("qtawesome")
    from types import SimpleNamespace
    import ui_.window.tor_services_page as services_page

    calls = []
    original_icon = services_page.qta.icon

    def capture_icon(name, *args, **kwargs):
        calls.append((name, kwargs.get("color")))
        return original_icon(name, *args, **kwargs)

    monkeypatch.setattr(services_page.qta, "icon", capture_icon)
    page = services_page.TorServicesSettingsPage(app_window=SimpleNamespace())
    try:
        light_color = services_page.desktop_palette("light").text
        dark_color = services_page.desktop_palette("dark").text
        page.apply_theme("light")
        page.apply_theme("dark")

        assert ("fa6s.arrow-up-right-from-square", light_color) in calls
        assert ("fa6s.arrow-up-right-from-square", dark_color) in calls
        assert page.open_manager_button.icon().isNull() is False
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()


def test_custom_tor_copy_socks_icon_tracks_light_and_dark_theme(qt_app, monkeypatch):
    pytest.importorskip("qtawesome")
    import ui_.window.tor_services_page as services_page
    from PySide6.QtWidgets import QPushButton

    page = services_page.TorServicesPage(management_only=True)
    try:
        button = QPushButton(page)
        button.setObjectName("settingsActionButton")
        button.setProperty("themeIconRole", "copy")
        calls = []
        original_icon = services_page.qta.icon

        def capture_icon(name, *args, **kwargs):
            calls.append((name, kwargs.get("color")))
            return original_icon(name, *args, **kwargs)

        monkeypatch.setattr(services_page.qta, "icon", capture_icon)
        page.apply_theme("dark")
        page.apply_theme("light")

        assert ("fa6s.copy", services_page.desktop_palette("dark").accent) in calls
        assert ("fa6s.copy", services_page.desktop_palette("light").accent) in calls
        assert button.icon().isNull() is False
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()



def test_custom_tor_service_copy_button_shows_temporary_success_check_and_restores(qt_app, monkeypatch):
    pytest.importorskip("qtawesome")
    import ui_.window.tor_services_page as services_page
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QPushButton

    page = services_page.TorServicesPage(management_only=True)
    calls = []
    original_icon = services_page.qta.icon

    def capture_icon(name, *args, **kwargs):
        calls.append((name, kwargs.get("color")))
        return original_icon(name, *args, **kwargs)

    monkeypatch.setattr(services_page.qta, "icon", capture_icon)
    card = None
    try:
        profile = {
            "id": "copy-feedback-test",
            "display_name": "Copy feedback test",
            "socks_port": 9150,
            "control_port": 9151,
            "dns_port": None,
        }
        card = page._create_service_card(profile, "bundle unavailable", {}, "")
        copy_button = next(
            button for button in card.findChildren(QPushButton)
            if button.text() == "Copy SOCKS endpoint"
        )

        page.apply_theme("dark")
        dark = services_page.desktop_palette("dark")
        assert ("fa6s.copy", dark.accent) in calls

        copy_button.click()
        assert QApplication.clipboard().text() == "127.0.0.1:9150"
        assert copy_button.property("copyFeedbackActive") is True
        timer = copy_button.findChild(QTimer, "customTorCopyFeedbackTimer")
        assert timer is not None
        assert timer.isSingleShot()
        assert timer.interval() == services_page._COPY_FEEDBACK_DURATION_MS
        assert timer.isActive()
        assert copy_button.toolTip() == "SOCKS endpoint copied to clipboard."
        assert ("fa6s.check", dark.success) in calls

        # A palette change during the acknowledgement keeps the check visible
        # and recolors it; the restore then uses the new accent color.
        page.apply_theme("light")
        light = services_page.desktop_palette("light")
        assert ("fa6s.check", light.success) in calls

        timer.stop()
        timer.timeout.emit()
        assert copy_button.property("copyFeedbackActive") is False
        assert copy_button.toolTip() == "Copy the loopback SOCKS endpoint for this isolated Tor profile."
        assert ("fa6s.copy", light.accent) in calls

        # A second click reuses and restarts the button-local timer.
        copy_button.click()
        assert QApplication.clipboard().text() == "127.0.0.1:9150"
        timer = copy_button.findChild(QTimer, "customTorCopyFeedbackTimer")
        assert timer.isActive()
        assert copy_button.property("copyFeedbackActive") is True
    finally:
        if card is not None:
            card.deleteLater()
        page.deleteLater()
        qt_app.processEvents()


def test_main_socks_gateway_settings_and_authentication_are_wired_safely():
    repository = Path(__file__).resolve().parents[1]
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    config = (repository / "src" / "config.py").read_text(encoding="utf-8")
    gateway = (repository / "src/torproxy/socks_gateway.py").read_text(encoding="utf-8")
    tor_source = (repository / "src" / "tor.py").read_text(encoding="utf-8")
    proxy_source = (repository / "src" / "proxy.py").read_text(encoding="utf-8")

    assert '"tor_socks_bind_all_interfaces": False' in config
    assert 'mainSocksLanAccessPreference' in settings
    assert 'generate_socks_gateway_credentials' in settings
    assert 'write_socks_gateway_credentials' in settings
    assert 'not encrypted' in settings
    assert 'traffic_recorder=record_proxy_traffic' in tor_source
    assert 'hmac.compare_digest' in gateway
    assert 'record_traffic=(route == "direct")' in proxy_source



def test_home_endpoint_cards_have_clear_copy_targets_and_consistent_exit_ip_summary():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert 'self._build_home_endpoint_card("SOCKS5", "socks")' in source
    assert 'self._build_home_endpoint_card("HTTP", "http")' in source
    assert 'endpoint_row.addWidget(endpoint_panel, 2)' in source
    assert 'endpoint_row.addWidget(self.exit_ip_card, 1)' in source
    assert 'QLabel("ADDRESS", card)' in source
    assert 'QLabel("PORT", card)' in source
    assert 'copy_button = QPushButton("Copy", card)' in source
    assert 'copy_button.setObjectName("homeEndpointCopy")' in source
    assert 'QPushButton#homeEndpointCopy' in source
    assert 'text-align: center;' in source[
        source.index("QPushButton#homeEndpointCopy {{"):
        source.index("QPushButton#homeEndpointCopy:hover")
    ]
    assert 'copy_button.setFixedSize(84, 32)' in source
    assert 'self._show_home_endpoint_copy_feedback(key)' in source
    assert '"copy_timer": copy_feedback_timer' in source
    assert 'controls["host"].clicked' not in source  # QToolButton.clicked is connected when the card is built.
    assert '_copy_home_endpoint_part(endpoint, "host")' in source
    assert '_copy_home_endpoint_part(endpoint, "port")' in source
    assert 'self._show_home_endpoint_copy_feedback(key, copied_item=copied_item)' in source
    assert 'copied_item = "address" if part == "host" else "port"' in source
    assert '_copy_home_endpoint_full(endpoint)' in source
    assert 'QApplication.clipboard().setText(f"{host}:{port}")' in source
    assert 'QFrame#homeEndpointCard, QFrame#homeExitIpCard' in source
    assert 'QFrame#systemProxyControls' not in source
    assert 'QFrame#homeMetricsPanel' in source
    assert 'self._home_connect_host = PulseButtonHost(self.connect_btn, self.home_content)' in source
    assert 'self.home_layout.addWidget(self._home_connect_host, 1)' in source
    assert 'connection_hint' not in source
    assert 'connectionHint' not in source
    assert 'connectionHero' not in source
    assert 'QLabel("BOOTSTRAP", metrics_panel)' in source
    assert 'QLabel#homeMetricCaption' in source
    assert 'left_metrics_layout.setAlignment(' in source
    assert 'Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter' in source
    assert 'right_metrics_layout.setAlignment(' in source
    assert 'Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter' in source
    assert 'metrics.addWidget(left_metrics, 1)' in source
    assert 'metrics.addWidget(separator, 0, Qt.AlignmentFlag.AlignCenter)' in source
    assert 'metrics.addWidget(right_metrics, 1)' in source
    assert 'separator.setFixedWidth(1)' in source
    assert 'separator.setFixedHeight(36)' in source
    normalized_source = " ".join(source.split())
    assert "QWidget#homeEndpointPanel, QWidget#homeMetricsLeft, QWidget#homeMetricsRight" in normalized_source
    assert 'http_proxy_bind_all_interfaces' in source
    assert 'tor_socks_bind_all_interfaces' in source
    assert 'LAN IP unavailable' in source



def test_home_endpoint_copy_button_centers_icon_and_text():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert 'copy_button = QPushButton("Copy", card)' in source
    assert 'copy_button.setObjectName("homeEndpointCopy")' in source
    assert "QPushButton#homeEndpointCopy" in source
    assert "text-align: center;" in source[
        source.index("QPushButton#homeEndpointCopy {{"):
        source.index("QPushButton#homeEndpointCopy:hover")
    ]
    assert "setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)" not in source


def test_home_exit_ip_card_matches_listener_cards_and_centers_its_value():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert "self.tor_ip_label.setAlignment(Qt.AlignmentFlag.AlignCenter)" in source
    assert "exit_ip_layout.addWidget(self.tor_ip_label, 1)" in source
    assert "endpoint_card_height = max(" in source
    assert "for card in endpoint_cards:\n            card.setFixedHeight(endpoint_card_height)" in source
    assert "self.exit_ip_card.setFixedHeight(endpoint_card_height)" in source
    assert 'exit_ip_title = QLabel("TOR EXIT IP", self.exit_ip_card)' in source


def test_developer_tor_separates_runtime_logs_from_service_activity_and_exposes_traffic_tools():
    repository = Path(__file__).resolve().parents[1]
    page = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")
    manager = (repository / "src/torproxy/onion_hosting.py").read_text(encoding="utf-8")
    traffic = (repository / "src/torproxy/onion_traffic.py").read_text(encoding="utf-8")

    assert page.count("clicked.connect(self.open_runtime_logs)") == 1
    assert "logs.clicked.connect(self.open_runtime_logs)" not in page
    assert "self.open_service_activity(data)" in page
    assert "def open_service_activity(self, service: dict)" in page
    assert "def traffic_snapshot(self, service_id: str | None = None)" in manager
    assert "def traffic_snapshots(self, service_ids: list[str])" in manager
    assert "def traffic_events(self, service_id: str, limit: int = 250)" in manager
    assert "batch_snapshot = getattr(manager, \"traffic_snapshots\", None)" in page
    assert '("incoming_bytes", "TOTAL IN")' in page
    assert '("outgoing_bytes", "TOTAL OUT")' in page
    assert "self._service_traffic_widgets" in page
    assert "QFrame#onionTrafficSummary" in page
    assert "def rotate_service_identity(self, profile_id: str)" in manager
    assert "self._traffic_relays[profile_id] = relay" in manager
    assert "OnionServiceRelay(profile_id, mappings, self._traffic_store)" in manager
    assert "self.store.record_connection_async(" in traffic
    assert "def _write_loop(" in traffic
    assert "self._request_buffer.find(b\"\\r\\n\")" in traffic
    assert "def _safe_request_path(raw_target: bytes) -> str" in traffic
    assert "self.path = _safe_request_path(" in traffic
    assert "query strings are not stored" in page


def test_developer_tor_service_cards_use_activity_and_rotatable_addresses():
    repository = Path(__file__).resolve().parents[1]
    page = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")
    card = page[page.index("    def _service_card("):]

    # Runtime log control uses a compact visible caption while preserving
    # its full accessible name and tooltip for assistive technology.
    assert 'QPushButton("Logs", runtime_actions_host)' in page
    assert 'self.runtime_logs_button.setToolTip("Tor runtime logs")' in page
    assert 'self.runtime_logs_button.setAccessibleName("Tor runtime logs")' in page
    assert 'runtime_actions.addWidget(self.runtime_logs_button)' in page
    assert 'activity = QPushButton("Request logs", card)' in card
    assert 'activity.clicked.connect(' in card
    assert 'new_address = QPushButton("New address", card)' in card
    assert 'bool(service.get("address")) and f"service:{service[\'id\']}" not in self._workers' in card
    assert 'new_address.clicked.connect(' in card
    assert 'def rotate_service_address(self, service: dict)' in page
    assert 'The current .onion address will stop working' in page
    assert 'manager.rotate_service_identity(service_id)' in page



def test_developer_tor_activity_exposes_per_port_events_and_error_counters():
    repository = Path(__file__).resolve().parents[1]
    page = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")
    store = (repository / "src/torproxy/onion_traffic.py").read_text(encoding="utf-8")

    assert '["Time (UTC)", "Onion port", "Protocol", "First request line / connection"' in page
    assert '("errors", "ERRORS")' in page
    assert '("errors", "ERR")' in page
    assert 'labels["errors"].setText' in page
    assert 'self._traffic_store.delete_service(profile_id)' in (
        repository / "src/torproxy/onion_hosting.py"
    ).read_text(encoding="utf-8")
    assert 'HTTP sessions  {stats[' in page
    assert "one first request line per TCP connection" in page
    assert "_MAX_CONNECTIONS_PER_PORT = 128" in store



def test_pulse_button_host_sizes_from_independent_available_geometry(qt_app):
    from PySide6.QtCore import QPoint
    from ui_.btn.pulse_button import PulseButton, PulseButtonHost

    button = PulseButton()
    host = PulseButtonHost(button)
    try:
        host.resize(400, 300)
        host.show()
        qt_app.processEvents()
        host._sync_button_geometry()

        assert button.diameter == 280
        assert button.pos() == QPoint(60, 10)
        assert host.size().width() == 400
        assert host.size().height() == 300

        host.resize(800, 400)
        qt_app.processEvents()
        host._sync_button_geometry()
        assert button.diameter == 380
        assert button.pos() == QPoint(210, 10)
        assert host.size().width() == 800
        assert host.size().height() == 400

        host.resize(1200, 900)
        qt_app.processEvents()
        host._sync_button_geometry()
        assert button.diameter == 420
        assert button.pos() == QPoint(390, 240)
        assert host.size().width() == 1200
        assert host.size().height() == 900
    finally:
        host.deleteLater()
        qt_app.processEvents()


def test_pulse_button_host_updates_connect_synchronously_on_resize(qt_app):
    from PySide6.QtCore import QPoint
    from ui_.btn.pulse_button import PulseButton, PulseButtonHost

    button = PulseButton()
    host = PulseButtonHost(button)
    try:
        host.resize(400, 300)
        host.show()
        qt_app.processEvents()

        host.resize(620, 360)

        # No processEvents(), QTimer wait, or manual sync between resize and assertion.
        assert button.diameter == 340
        assert button.pos() == QPoint(140, 10)
    finally:
        host.deleteLater()
        qt_app.processEvents()


def test_pulse_button_defers_artwork_resampling_until_live_resize_ends(qt_app, monkeypatch):
    from ui_.btn.pulse_button import PulseButton, PulseButtonHost

    button = PulseButton()
    host = PulseButtonHost(button)
    host.resize(400, 300)
    host.show()
    qt_app.processEvents()

    original_refresh = button._refresh_circle_backgrounds
    refreshes = []

    def tracked_refresh():
        refreshes.append(button.diameter)
        original_refresh()

    monkeypatch.setattr(button, "_refresh_circle_backgrounds", tracked_refresh)
    original_pixmap_size = button._idle_circle_pixmap.size()
    try:
        button.set_live_resize_active(True)

        # A sequence of native resize frames updates the actual control geometry
        # synchronously but must not repeatedly scale the source PNG artwork.
        host.resize(620, 360)
        assert button.diameter == 340
        host.resize(800, 400)
        assert button.diameter == 380
        assert button._idle_circle_pixmap.size() == original_pixmap_size
        assert refreshes == []
        assert button._circle_background_refresh_pending

        # The cached image is drawn into the current widget rect during the drag.
        rendered = button.grab().toImage()
        assert rendered.size() == button.size()

        # Release performs exactly one high-quality rebuild for the final size.
        button.set_live_resize_active(False)
        assert refreshes == [380]
        assert not button._circle_background_refresh_pending
        dpr = max(1.0, float(button.devicePixelRatioF()))
        logical_size = max(1, int(round(192.0 * (380 / 264.0) * 0.94)))
        assert button._idle_circle_pixmap.width() == int(round(logical_size * dpr))
    finally:
        host.deleteLater()
        qt_app.processEvents()


def test_settings_navigation_breakpoints_have_hysteresis_dead_bands():
    from ui_.window.setting_window import _settings_navigation_mode

    assert _settings_navigation_mode(850, "row") == "row"
    assert _settings_navigation_mode(830, "row") == "grid"
    assert _settings_navigation_mode(1190, "row") == "row"
    assert _settings_navigation_mode(1200, "row") == "rail"
    assert _settings_navigation_mode(1170, "rail") == "rail"
    assert _settings_navigation_mode(1150, "rail") == "row"
    assert _settings_navigation_mode(800, "rail") == "grid"


def test_statistics_breakpoints_have_hysteresis_dead_bands():
    from ui_.window.statistics_window import _hysteretic_bucket, _hysteretic_below

    assert _hysteretic_bucket(990, (980,), 0) == 0
    assert _hysteretic_bucket(1000, (980,), 0) == 1
    assert _hysteretic_bucket(970, (980,), 1) == 1
    assert _hysteretic_bucket(950, (980,), 1) == 0
    assert _hysteretic_below(630, 650, False)
    assert not _hysteretic_below(635, 650, False)
    assert _hysteretic_below(665, 650, True)
    assert not _hysteretic_below(670, 650, True)


def test_pulse_button_animation_phase_advances_from_monotonic_time(qt_app, monkeypatch):
    from ui_.btn import pulse_button

    monkeypatch.setattr(pulse_button, "visual_theme_key", lambda: "violet")
    monkeypatch.setattr(pulse_button, "system_animations_enabled", lambda: True)
    clock = {"now": 100.0}
    monkeypatch.setattr(pulse_button.time, "monotonic", lambda: clock["now"])

    button = pulse_button.PulseButton()
    try:
        button._phase_started_at = 100.0
        button._refresh_animation_phase()
        first_phase = button._pulse_radius

        # No QPropertyAnimation tick is needed: the next resize paint can
        # recover the phase directly from elapsed wall-clock time.
        clock["now"] += 0.5
        button._refresh_animation_phase()
        assert button._pulse_radius > first_phase
        assert button._pulse_radius <= 124.0
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_home_resize_breakpoints_use_hysteresis_dead_bands():
    from ui_.window.proxy_window import _hysteretic_below

    assert not _hysteretic_below(670, 680, False, margin=18)
    assert _hysteretic_below(661, 680, False, margin=18)
    assert _hysteretic_below(695, 680, True, margin=18)
    assert not _hysteretic_below(699, 680, True, margin=18)


def test_pulse_button_pauses_animation_drivers_without_extra_resize_timer(qt_app, monkeypatch):
    from PySide6.QtCore import QAbstractAnimation
    from ui_.btn import pulse_button

    monkeypatch.setattr(pulse_button, "visual_theme_key", lambda: "violet")
    monkeypatch.setattr(pulse_button, "system_animations_enabled", lambda: True)
    button = pulse_button.PulseButton()
    button.show()
    qt_app.processEvents()
    try:
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        assert button.halo_anim.state() == QAbstractAnimation.State.Running

        # Geometry-driven paints are enough during native sizing. A second
        # periodic repaint source only competes with the window's resize loop.
        button.set_live_resize_active(True)
        assert button.outer_anim.state() == QAbstractAnimation.State.Paused
        assert button.halo_anim.state() == QAbstractAnimation.State.Paused
        assert not hasattr(button, "_live_resize_refresh_timer")

        button.set_live_resize_active(False)
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        assert button.halo_anim.state() == QAbstractAnimation.State.Running
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_pulse_button_host_keeps_the_minimum_button_centered_in_small_geometry(qt_app):
    from ui_.btn.pulse_button import PulseButton, PulseButtonHost

    button = PulseButton()
    host = PulseButtonHost(button)
    try:
        host.resize(80, 70)
        host.show()
        qt_app.processEvents()
        host._sync_button_geometry()

        assert button.diameter == 96
        assert button.width() == button.height() == 96
        assert button.x() == (host.contentsRect().width() - 96) // 2
        assert button.y() == (host.contentsRect().height() - 96) // 2
        assert PulseButtonHost.diameter_for_size(400, 300) == 280
        assert PulseButtonHost.diameter_for_size(80, 70) == 96
    finally:
        host.close()
        host.deleteLater()
        qt_app.processEvents()


def test_home_resize_work_is_coalesced_and_connect_geometry_is_host_owned():
    repository = Path(__file__).resolve().parents[1]
    home_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    button_source = (repository / "src/ui_/btn/pulse_button.py").read_text(encoding="utf-8")

    initialization_start = home_source.index("self.timer_data_usage = QTimer(self)")
    initialization_end = home_source.index("self._update_home_responsive_layout()", initialization_start)
    initialization = home_source[initialization_start:initialization_end]
    assert "self._home_resize_timer = QTimer(self)" in initialization
    assert "self._home_resize_timer.setSingleShot(True)" in initialization
    assert "self._home_resize_timer.setInterval(240)" in initialization
    assert "self._home_resize_timer.timeout.connect(self._apply_home_resize_update)" in initialization
    assert "self._home_live_resize_timer = QTimer(self)" in initialization
    assert "self._home_live_resize_timer.setSingleShot(True)" in initialization
    assert "self._home_live_resize_timer.setInterval(0)" in initialization
    assert "self._home_live_resize_timer.timeout.connect(" in initialization

    proxy_class = home_source.index("class ProxyWindow")
    resize_start = home_source.index("    def resizeEvent(self, event) -> None:", proxy_class)
    resize_end = home_source.index("\n    def ", resize_start + 10)
    resize_event = home_source[resize_start:resize_end]
    assert "if self._live_resize_active:" in resize_event
    assert "if not live_timer.isActive():" in resize_event
    assert "live_timer.start()" in resize_event
    assert "resize_timer.start()" in resize_event
    assert "self._apply_home_live_resize_update()" in resize_event

    live_start = home_source.index("def _apply_home_live_resize_update(self)")
    live_end = home_source.index("\n    def ", live_start + 10)
    live_method = home_source[live_start:live_end]
    assert "if not self._live_resize_active" in live_method
    assert "self._update_home_responsive_layout(refresh_status=False)" in live_method

    resize_state_start = home_source.index("def set_live_resize_active(self, active: bool)")
    resize_state_end = home_source.index("\n    def ", resize_state_start + 10)
    resize_state = home_source[resize_state_start:resize_state_end]
    assert "self._apply_home_live_resize_update()" in resize_state
    assert "live_timer.stop()" in resize_state
    assert "resize_timer.stop()" in resize_state
    # Releasing the mouse flushes the final geometry on the next Qt turn
    # while preserving the 240 ms debounce for later non-native resizes.
    assert "QTimer.singleShot(0, self._apply_home_resize_update)" in resize_state
    assert "live_timer.start()" not in resize_state

    assert "self._home_connect_host = PulseButtonHost(self.connect_btn, self.home_content)" in home_source
    assert "self.home_layout.addWidget(self._home_connect_host, 1)" in home_source
    assert "class PulseButtonHost(QWidget):" in button_source
    assert "self._sync_button_geometry()" in button_source
    assert "def set_live_resize_active(self, active: bool) -> None:" in button_source
    assert "_live_resize_refresh_timer" not in button_source
    assert "self._circle_background_refresh_pending = True" in button_source
    assert "if not active and self._circle_background_refresh_pending:" in button_source
    assert "self.button.set_diameter(diameter)" in button_source
    assert "self.button.move(target_position)" in button_source
    set_diameter = button_source[
        button_source.index("def set_diameter"):
        button_source.index("def _refresh_animation_phase")
    ]
    assert "updateGeometry()" not in set_diameter

def test_home_page_uses_adaptive_compact_layout_without_scrollbars():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    pulse = (repository / "src/ui_/btn/pulse_button.py").read_text(encoding="utf-8")

    assert "QScrollArea" not in source
    assert "home_scroll" not in source
    assert "self.home_content = QWidget(self)" in source
    assert "self.home_content.setSizePolicy(" in source
    assert "def _update_home_responsive_layout(self, *, refresh_status: bool = True)" in source
    assert "def resizeEvent(self, event) -> None:" in source
    assert 'below("very_compact_height", height, 490)' in source
    assert 'below("compact_height", height, 640)' in source
    assert 'below("dense_height", height, 560)' in source
    assert "height_thresholds = (490, 530, 570, 630, 700)" in source
    assert "self._home_metrics_panel.setFixedHeight(" in source
    assert 'QFrame#homeMetricsPanel' in source
    assert 'QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed' in source
    assert 'self.btn_status.setWordWrap(False)' in source
    assert "self.connection_status_frame.setMinimumHeight(48)" in source
    assert "self.connection_status_frame.setMaximumHeight(63)" in source
    assert 'self.btn_status_icon.setObjectName("connectionStatusIcon")' in source
    assert 'qta.icon("fa6s.circle-check", color=color)' in source
    assert 'QLabel#connectionStatusText[connectionState="connected"]' in source
    pill_start = source.index("class ConnectionStatusPill")
    pill_end = source.index("class ProxyWindow", pill_start)
    pill = source[pill_start:pill_end]
    assert "def set_status_text(self, label: QLabel, text: str, max_width: int)" in pill
    assert "metrics.elidedText(" in pill
    assert "self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)" in pill
    assert "Qt.WidgetAttribute.WA_NoSystemBackground" not in pill
    assert "Paint only the rounded capsule." in pill
    assert "QPainter.RenderHint.Antialiasing" in pill
    assert "painter.drawRoundedRect(rect, radius, radius)" in pill
    assert "QFrame#connectionStatusFrame" not in source
    assert 'self.home_layout.addWidget(self._home_connect_host, 1)' in source
    assert 'self.connection_status_frame.setMaximumWidth(900)' in source
    assert "def set_diameter(self, diameter: int) -> None:" in pulse
    assert "diameter = max(96, min(420, int(diameter)))" in pulse
    assert "scale = min(self.width(), self.height()) / 264.0" in pulse

def test_connection_status_pill_resizes_for_dynamic_status_text(qt_app):
    from PySide6.QtWidgets import QHBoxLayout, QLabel
    from ui_.window.proxy_window import ConnectionStatusPill

    pill = ConnectionStatusPill()
    layout = QHBoxLayout(pill)
    layout.setContentsMargins(20, 3, 20, 3)
    label = QLabel(pill)
    layout.addWidget(label)

    try:
        pill.set_status_text(label, "CONNECTED", 400)
        short_width = pill.width()

        pill.set_status_text(label, "CHECKING PORTS…", 400)
        checking_width = pill.width()
        assert checking_width > short_width
        assert label.text() == "CHECKING PORTS…"
        assert checking_width == label.width() + 42
        assert label.property("statusTextElided") is False
        assert getattr(label, "_torproxy_status_text_elided") is False

        # A diagnostic tooltip must not be mistaken for text clipping.
        label.setToolTip("Current stage: Checking listener ports")
        assert getattr(label, "_torproxy_status_text_elided") is False

        long_status = "CONNECTED · 123/123 TOR INSTANCES READY"
        pill.set_status_text(label, long_status, 140)
        assert pill.width() <= 140
        assert label.text() != long_status
        assert label.toolTip() == long_status
        assert label.property("statusTextElided") is True
        assert getattr(label, "_torproxy_status_text_elided") is True
    finally:
        pill.close()
        pill.deleteLater()
        qt_app.processEvents()



def test_connection_status_pill_reserves_space_for_success_check(qt_app):
    from PySide6.QtWidgets import QHBoxLayout, QLabel
    from ui_.window.proxy_window import ConnectionStatusPill

    pill = ConnectionStatusPill()
    layout = QHBoxLayout(pill)
    layout.setContentsMargins(20, 3, 20, 3)
    layout.setSpacing(7)
    icon = QLabel(pill)
    icon.setObjectName("connectionStatusIcon")
    icon.setFixedSize(16, 16)
    icon.setVisible(True)
    label = QLabel(pill)
    layout.addWidget(icon)
    layout.addWidget(label)

    try:
        pill.set_status_text(label, "CONNECTED TO TOR", 400)
        assert pill.width() == label.width() + 65
        icon.setVisible(False)
        pill.set_status_text(label, "NOT CONNECTED", 400)
        assert pill.width() == label.width() + 42
    finally:
        pill.close()
        pill.deleteLater()
        qt_app.processEvents()


def test_connection_status_pill_renders_over_its_parent_background(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QWidget
    from ui_.window.proxy_window import ConnectionStatusPill

    parent = QWidget()
    parent_color = QColor("#314159")
    palette = parent.palette()
    palette.setColor(QPalette.ColorRole.Window, parent_color)
    parent.setPalette(palette)
    parent.setStyleSheet("background-color: #314159;")
    parent.setAutoFillBackground(True)

    pill = ConnectionStatusPill(parent)
    try:
        parent.resize(260, 58)
        pill.setGeometry(10, 10, 240, 38)
        pill.set_theme_mode("dark")
        pill.set_connection_state("connected")
        parent.show()
        qt_app.processEvents()

        image = parent.grab().toImage()
        # The capsule is visible in its centre, but its outer corner pixels
        # show the actual parent surface rather than a black rectangle.
        assert image.pixelColor(130, 29) != parent_color
        # The parent background is inherited by the custom-painted child;
        # the transparent QSS surface must not replace it with a palette fill.
        assert image.pixelColor(10, 10) == parent_color
        assert image.pixelColor(11, 11) == parent_color
        assert not pill.testAttribute(
            Qt.WidgetAttribute.WA_StyledBackground
        )
        assert pill.testAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground
        )
        assert pill.testAttribute(
            Qt.WidgetAttribute.WA_NoSystemBackground
        )
    finally:
        parent.close()
        parent.deleteLater()
        qt_app.processEvents()


def test_pulse_button_can_shrink_without_losing_its_animation_geometry(qt_app):
    from ui_.btn.pulse_button import PulseButton

    button = PulseButton()
    try:
        assert button.size().width() == 264
        button.set_diameter(144)
        assert button.size().width() == 144
        assert button.size().height() == 144
        assert button.diameter == 144
        button.set_diameter(480)
        assert button.diameter == 420
        button.set_diameter(70)
        assert button.diameter == 96
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()



def test_home_event_log_uses_an_overlay_on_narrow_windows_and_docks_on_wide_windows():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    log_source = (repository / "src/ui_/window/log_window.py").read_text(encoding="utf-8")

    assert "self._logs_overlay_mode = False" in source
    assert "def _sync_logs_overlay_mode(self) -> bool:" in source
    assert "def _logs_home_available_width(self) -> int:" in source
    assert "window_width - int(self._logs_drawer_width())" in source
    assert "available_home_width < (820 + int(drawer_width))" in source
    assert "target_overlay_mode = available_home_width < 820" in source
    assert "return max(0, int(home.width()))" in source
    assert "self.main_layout.removeWidget(widget)" in source
    assert "self.main_layout.insertWidget(0, widget, 0)" in source
    assert "QPropertyAnimation(widget, property_name, self)" in source
    assert 'self._start_logs_animation(\n                b"geometry",' in source
    assert 'self._start_logs_animation(b"maximumWidth", target_width)' in source
    assert "animation.setEndValue(target_width)" in source
    assert "widget.setGeometry(target_geometry)" in source
    assert "self._logs_overlay_width: int | None = None" in source
    assert "self._logs_last_docked_width: int | None = None" in source
    assert "preserved_width = self._logs_last_docked_width or max(current_width, target_width)" in source
    assert "self._logs_overlay_width" in source
    assert "self.logs_widget.raise_()" in source
    assert "self._sync_logs_overlay_mode()" in source
    assert "def show_logs(self):" in source

    assert "widget.set_overlay_mode(True)" in source
    assert "widget.set_overlay_mode(False)" in source
    assert 'self.setProperty("overlay", "false")' in log_source
    assert 'QWidget#logsDrawer[overlay="true"]' in log_source
    assert 'overlay_surface, overlay_border, accent = p.surface, p.border, p.accent' in log_source
    assert "path.quadTo(right, rect.top(), right, rect.top() + radius)" in log_source
    assert "path.quadTo(right, rect.bottom(), right - radius, rect.bottom())" in log_source
    assert "painter.fillPath(path, QColor(self._overlay_surface_color))" in log_source
    assert "self._overlay_border_color = overlay_border" in log_source
    assert "self._overlay_accent_color = accent" in log_source
    assert 'QPushButton(qta.icon("fa6s.file-lines"), "Tor log")' in log_source

    overlay_switch = source.index("self.main_layout.removeWidget(widget)")
    dock_switch = source.index("self.main_layout.insertWidget(0, widget, 0)")
    assert overlay_switch < dock_switch

def test_event_log_mode_threshold_uses_actual_home_width_in_each_mode(qt_app):
    from types import SimpleNamespace
    from ui_.window.proxy_window import ProxyWindow

    home_width = {"value": 1179}
    home = SimpleNamespace(width=lambda: home_width["value"])
    window_width = {"value": 1179}
    window = SimpleNamespace(
        width=lambda: window_width["value"],
        logs_open=True,
        _logs_overlay_mode=False,
        _logs_overlay_width=None,
        _logs_last_docked_width=360,
        _logs_drawer_width=lambda: 360,
        home_content=home,
    )

    # Docked mode: the drawer takes 360px from the Home layout.
    assert ProxyWindow._logs_home_available_width(window) == 819

    # Floating mode: count the full Home area, including the region underneath
    # the overlay; do not subtract the floating drawer from Home's width.
    window._logs_overlay_mode = True
    assert ProxyWindow._logs_home_available_width(window) == 1179

    # With a 360px drawer, floating mode re-docks at 1180px: this leaves
    # exactly 820px for Home after the drawer is attached again.
    assert 1179 < 820 + 360
    home_width["value"] = 1180
    window_width["value"] = 1180
    assert ProxyWindow._logs_home_available_width(window) == 1180
    assert not (ProxyWindow._logs_home_available_width(window) < 820 + 360)

    # Once docked at that same window size, Home is exactly 820px wide.
    window._logs_overlay_mode = False
    assert ProxyWindow._logs_home_available_width(window) == 820

    window.logs_open = False
    assert ProxyWindow._logs_home_available_width(window) == 1180


def test_floating_event_log_paints_an_opaque_surface_and_labels_tor_log(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage
    from ui_.window.log_window import LogWindow
    from ui_.window.design import desktop_palette

    log = LogWindow()
    try:
        log.apply_theme("dark")
        log.set_overlay_mode(True)
        log.resize(260, 360)
        log.show()
        qt_app.processEvents()

        image = QImage(log.size(), QImage.Format.Format_ARGB32)
        image.fill(QColor("#ff00ff"))
        log.render(image)

        assert image.pixelColor(5, 120).name() == desktop_palette("dark").surface
        assert log.btn_open_tor_log.text() == "Tor log"
        assert log.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    finally:
        log.close()
        log.deleteLater()
        qt_app.processEvents()

def test_home_keeps_status_at_top_with_a_minimum_gap_and_polishes_bottom_actions():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    status_index = source.index("self.home_layout.addWidget(self._home_status_row, 0)")
    connect_host_index = source.index("self.home_layout.addWidget(self._home_connect_host, 1)", status_index)
    metrics_index = source.index("self.home_layout.addWidget(metrics_panel)", connect_host_index)
    assert status_index < connect_host_index < metrics_index
    status_setup = source[source.index('self.btn_status = QLabel'):status_index]
    assert "self.home_layout.addStretch(1)" not in status_setup
    assert "The capsule and its independent round recovery action stay above Connect." in status_setup

    assert "utility_row.setSpacing(10)" in source
    assert "button.setMinimumHeight(42)" in source
    assert "button.setMaximumHeight(48)" in source

    action_order = [
        source.index('utility_row.addWidget(self.btn_log, 1)'),
        source.index('utility_row.addWidget(self.btn_open_browser, 1)'),
        source.index('utility_row.addWidget(self.btn_change_identity, 1)'),
        source.index('utility_row.addWidget(self.btn_whatismyip, 1)'),
    ]
    assert action_order == sorted(action_order)
    assert 'self._home_utility_buttons = (\n            self.btn_log,\n            self.btn_open_browser,' in source
    assert 'self.btn_log.setIcon(qta.icon("fa6s.list-ul", color=icon_color))' in source
    assert 'qta.icon("fa6s.arrow-up-right-from-square", color=icon_color)' in source
    utility_icon_sizing = source[
        source.index("for index, button in enumerate(self._home_utility_buttons):"):
        source.index("self._home_metrics_layout.setDirection")
    ]
    assert "QSize(12, 12) if dense_height else" in utility_icon_sizing
    assert "QSize(14, 14) if compact else QSize(16, 16)" in utility_icon_sizing
    assert "QPushButton#secondaryAction:hover" in source
    assert "QPushButton#secondaryAction:pressed" in source
    assert "QPushButton#secondaryAction:checked" in source
    assert "QPushButton#secondaryAction:disabled" in source



def test_window_system_menu_native_shortcuts_and_caption_right_click_are_routed_to_qt():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    geometry_source = (repository / "src/ui_/window/native_geometry.py").read_text(encoding="utf-8")

    assert "_WM_SYSKEYDOWN = 0x0104" in geometry_source
    assert "_WM_NCRBUTTONUP = 0x00A5" in geometry_source
    assert "_WM_SYSCOMMAND = 0x0112" in geometry_source
    assert "native_message.message == _WM_NCRBUTTONUP" in source
    assert "native_message.message == _WM_SYSKEYDOWN" in source
    assert "native_message.message == _WM_SYSCOMMAND" in source
    assert "self._queue_window_system_menu(keyboard=True)" in source
    assert "self._queue_window_system_menu(QCursor.pos())" in source
    assert "menu.popup(position)" in source


def test_window_system_menu_actions_follow_maximized_and_minimized_state():
    import ui

    class _Action:
        def __init__(self):
            self.enabled = None

        def setEnabled(self, enabled):
            self.enabled = enabled

    fake = SimpleNamespace(
        window_system_actions={key: _Action() for key in (
            "restore", "move", "size", "minimize", "maximize", "close"
        )},
        isMaximized=lambda: False,
        isMinimized=lambda: False,
    )
    ui.Window._sync_window_system_menu_actions(fake)
    assert {key: action.enabled for key, action in fake.window_system_actions.items()} == {
        "restore": False,
        "move": True,
        "size": True,
        "minimize": True,
        "maximize": True,
        "close": True,
    }

    fake.isMaximized = lambda: True
    ui.Window._sync_window_system_menu_actions(fake)
    assert {key: action.enabled for key, action in fake.window_system_actions.items()} == {
        "restore": True,
        "move": False,
        "size": False,
        "minimize": True,
        "maximize": False,
        "close": True,
    }

    fake.isMaximized = lambda: False
    fake.isMinimized = lambda: True
    ui.Window._sync_window_system_menu_actions(fake)
    assert fake.window_system_actions["restore"].enabled is True
    assert fake.window_system_actions["move"].enabled is False
    assert fake.window_system_actions["size"].enabled is False
    assert fake.window_system_actions["minimize"].enabled is False
    assert fake.window_system_actions["maximize"].enabled is False
    assert fake.window_system_actions["close"].enabled is True


def test_window_system_menu_uses_current_dark_and_light_palette(monkeypatch):
    import ui
    from ui_.window.design import desktop_palette

    styles = []
    icons = []

    class _Menu:
        def setStyleSheet(self, stylesheet):
            styles.append(stylesheet)

    class _Action:
        def setIcon(self, icon):
            icons.append(icon)

    fake = SimpleNamespace(
        window_system_menu=_Menu(),
        window_system_actions={key: _Action() for key in (
            "restore", "move", "size", "minimize", "maximize", "close"
        )},
    )
    monkeypatch.setattr(ui.qta, "icon", lambda name, color: (name, color))

    dark = desktop_palette("dark")
    ui.Window._sync_window_system_menu_theme(fake, "dark")
    assert f"background-color: {dark.surface};" in styles[-1]
    assert f"color: {dark.text};" in styles[-1]
    assert f"border: 1px solid {dark.border};" in styles[-1]
    assert f"background-color: {dark.selected};" in styles[-1]
    assert ("fa6s.xmark", dark.danger) in icons

    light = desktop_palette("light")
    ui.Window._sync_window_system_menu_theme(fake, "light")
    assert f"background-color: {light.surface};" in styles[-1]
    assert f"border: 1px solid {light.border};" in styles[-1]
    assert f"background-color: {light.selected};" in styles[-1]
    assert ("fa6s.xmark", light.danger) in icons

def test_window_system_menu_does_not_call_unsupported_qmenu_icon_size_api():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    start = source.index("def _create_window_system_menu(self):")
    end = source.index("def _sync_window_system_menu_actions(self):", start)
    construction = source[start:end]

    # QMenu has no setIconSize() in PySide6. Per-action icons already carry
    # their own artwork and the menu uses the application style for sizing.
    assert "window_system_menu.setIconSize(" not in construction
    assert "self.window_system_menu.setSeparatorsCollapsible(False)" in construction
    assert "action.setIcon(qta.icon(icon_name, color=color))" in source

def test_window_system_menu_close_and_taskbar_close_hide_to_tray():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    construction = source[
        source.index("def _create_window_system_menu(self):"):
        source.index("def _sync_window_system_menu_actions(self):")
    ]
    assert 'close_action = QAction("Close", self)' in construction
    assert 'close_action.setShortcut(QKeySequence("Alt+F4"))' in construction
    assert "close_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)" in construction
    assert "self.addAction(close_action)" in construction
    assert "close_action.triggered.connect(self.hide_to_tray)" in construction
    assert 'self.window_system_actions["close"].triggered.connect(self.close)' not in construction

    geometry_source = (repository / "src/ui_/window/native_geometry.py").read_text(encoding="utf-8")
    assert "_SC_CLOSE = 0xF060" in geometry_source
    native_event = source[
        source.index("def nativeEvent(self, event_type, message):"):
        source.index("def ", source.index("def nativeEvent(self, event_type, message):") + 5)
    ]
    assert "system_command == _SC_CLOSE" in native_event
    assert "QTimer.singleShot(0, self.hide_to_tray)" in native_event
    assert "self._request_exit()" not in native_event
    assert "self.tray_exit_action.triggered.connect(self.ask_close)" in source


def test_exit_requests_are_deferred_and_coalesced(monkeypatch):
    import ui

    scheduled = []
    calls = []

    def ask_close():
        calls.append("exit")
        # A duplicate Alt+F4/native SC_CLOSE arriving during the modal
        # confirmation must not open a second confirmation dialog.
        ui.Window._request_exit(fake)

    fake = SimpleNamespace(
        _exit_request_pending=False,
        _exit_request_in_progress=False,
        _exit_authorized=False,
        _shutdown_in_progress=False,
        _shutdown_complete=False,
        ask_close=ask_close,
    )
    fake._dispatch_exit_request = lambda: ui.Window._dispatch_exit_request(fake)
    monkeypatch.setattr(ui.QTimer, "singleShot", lambda delay, callback: scheduled.append(callback))

    ui.Window._request_exit(fake)
    ui.Window._request_exit(fake)
    assert len(scheduled) == 1
    assert fake._exit_request_pending is True

    scheduled.pop(0)()
    assert calls == ["exit"]
    assert scheduled == []
    assert fake._exit_request_pending is False
    assert fake._exit_request_in_progress is False


def test_custom_titlebar_window_controls_fill_right_edge_without_gaps(qt_app):
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtWidgets import QMainWindow
    from ui import (
        _HTCAPTION,
        _HTCLIENT,
        _HTMAXBUTTON,
        _HTRIGHT,
        _HTTOPRIGHT,
        _native_resize_hit_test,
        _native_titlebar_hit_test,
    )
    from ui_.window.custom_titlebar import CustomTitleBar

    class _TitleBarHost(QMainWindow):
        def hide_to_tray(self):
            self.hide()

    parent = _TitleBarHost()
    titlebar = CustomTitleBar(parent)
    try:
        titlebar.resize(900, 40)
        titlebar.show()
        titlebar.layout().activate()
        qt_app.processEvents()

        controls = titlebar.window_controls
        controls.layout().activate()
        qt_app.processEvents()
        buttons = (titlebar.btn_min, titlebar.btn_max, titlebar.btn_close)
        assert controls.geometry() == QRect(900 - 3 * 46, 0, 3 * 46, 40)
        assert controls.layout().getContentsMargins() == (0, 0, 0, 0)
        assert controls.layout().spacing() == 0
        assert titlebar.layout().getContentsMargins() == (12, 0, 0, 0)

        for button in buttons:
            assert button.height() == titlebar.height() == 40
            assert button.y() == 0
            assert button.width() == 46

        assert buttons[0].x() == 0
        assert buttons[1].x() == buttons[0].geometry().right() + 1
        assert buttons[2].x() == buttons[1].geometry().right() + 1
        assert buttons[-1].geometry().right() == controls.rect().right()
        assert controls.geometry().right() == titlebar.rect().right()

        def in_titlebar(button):
            return QRect(button.mapTo(titlebar, QPoint(0, 0)), button.size())

        minimize_rect, maximize_rect, close_rect = map(in_titlebar, buttons)
        other_buttons = (minimize_rect, close_rect)
        assert _native_titlebar_hit_test(
            maximize_rect.center(), titlebar.rect(), maximize_rect, other_buttons
        ) == _HTMAXBUTTON
        assert _native_titlebar_hit_test(
            close_rect.center(), titlebar.rect(), maximize_rect, other_buttons
        ) == _HTCLIENT
        assert _native_titlebar_hit_test(
            QPoint(150, 20), titlebar.rect(), maximize_rect, other_buttons
        ) == _HTCAPTION

        # Buttons visually occupy the outer corners, but Windows keeps the
        # narrow native frame strip available for resizing before button hit tests.
        assert close_rect.contains(QPoint(898, 2))
        frame_rect = QRect(0, 0, titlebar.width(), titlebar.height())
        assert _native_resize_hit_test(QPoint(898, 2), frame_rect) == _HTTOPRIGHT
        assert _native_resize_hit_test(QPoint(898, 20), frame_rect) == _HTRIGHT
    finally:
        titlebar.close()
        parent.close()
        titlebar.deleteLater()
        parent.deleteLater()
        qt_app.processEvents()


def test_custom_titlebar_controls_use_square_edges_and_full_strip_dimensions():
    repository = Path(__file__).resolve().parents[1]
    titlebar = (repository / "src/ui_/window/custom_titlebar.py").read_text(encoding="utf-8")
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    assert "_TITLE_BAR_HEIGHT = 40" in titlebar
    assert "_WINDOW_CONTROL_BUTTON_WIDTH = 46" in titlebar
    assert "button.setFixedSize(_WINDOW_CONTROL_BUTTON_WIDTH, _TITLE_BAR_HEIGHT)" in titlebar
    assert "self.window_controls_layout.setContentsMargins(0, 0, 0, 0)" in titlebar
    assert "self.window_controls_layout.setSpacing(0)" in titlebar
    assert "layout.setContentsMargins(12, 0, 0, 0)" in titlebar
    assert "QWidget#titleBarWindowControls" in ui_source
    assert "border-radius: 0px;" in ui_source
    assert "QPushButton#titleBarCloseButton:pressed" in ui_source

def test_system_move_positions_pointer_at_titlebar_center_before_posting(monkeypatch):
    from PySide6.QtCore import QPoint, QRect

    import ui

    events = []

    class _NativeFunction:
        def __init__(self, callback):
            self.callback = callback
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self.callback(*args)

    class _TitleBar:
        def rect(self):
                return QRect(0, 0, 900, 40)

        def mapToGlobal(self, point):
            from PySide6.QtCore import QPoint
            return QPoint(120, 240) + point

    fake_user32 = SimpleNamespace(
        PostMessageW=_NativeFunction(
            lambda *_args: events.append(("post", *_args[1:])) or 1
        )
    )
    fake = SimpleNamespace(
        _native_snap_hwnd=1234,
        _native_user32=fake_user32,
        title_bar=_TitleBar(),
        winId=lambda: 1234,
    )
    monkeypatch.setattr(ui, "IS_WINDOWS", True)
    monkeypatch.setattr(
        ui,
        "QCursor",
        SimpleNamespace(setPos=lambda point: events.append(("cursor", point))),
    )

    ui.Window._post_native_system_command(fake, ui._SC_MOVE)

    assert len(events) == 2
    assert events[0][0] == "cursor"
    expected_center = QPoint(120, 240) + QRect(0, 0, 900, 40).center()
    assert events[0][1] == expected_center
    assert events[1][0] == "post"
    assert int(getattr(events[1][1], "value", events[1][1])) == ui._WM_SYSCOMMAND
    assert int(getattr(events[1][2], "value", events[1][2])) == ui._SC_MOVE


def test_system_size_command_does_not_reposition_pointer(monkeypatch):
    import ui

    posted = []

    class _NativeFunction:
        def __init__(self):
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            posted.append(args)
            return 1

    fake = SimpleNamespace(
        _native_snap_hwnd=1234,
        _native_user32=SimpleNamespace(PostMessageW=_NativeFunction()),
        title_bar=object(),
        winId=lambda: 1234,
    )
    monkeypatch.setattr(ui, "IS_WINDOWS", True)
    monkeypatch.setattr(
        ui,
        "QCursor",
        SimpleNamespace(setPos=lambda _point: pytest.fail("Size must not move the cursor")),
    )

    ui.Window._post_native_system_command(fake, ui._SC_SIZE)
    assert len(posted) == 1
    assert posted[0][2].value == ui._SC_SIZE

def test_page_theme_is_applied_only_when_its_cached_appearance_is_stale(monkeypatch):
    import ui

    monkeypatch.setattr(ui, "visual_theme_key", lambda: "violet")
    applied = []
    page = SimpleNamespace(
        _torproxy_theme_signature=("dark", "violet"),
        apply_theme=lambda mode: applied.append(mode),
    )

    stripped = []
    scoped = []
    owner = SimpleNamespace(
        _strip_scoped_theme_overrides=lambda target: stripped.append(target),
        _apply_scoped_theme_overrides=lambda target, mode: scoped.append((target, mode)),
    )
    assert ui.Window._ensure_page_theme(owner, page, "dark") is False
    assert applied == []
    assert stripped == []
    assert scoped == []

    assert ui.Window._ensure_page_theme(owner, page, "light") is True
    assert applied == ["light"]
    assert stripped == [page]
    assert scoped == [(page, "light")]
    assert page._torproxy_theme_signature == ("light", "violet")
    assert ui.Window._ensure_page_theme(owner, page, "light") is False

    monkeypatch.setattr(ui, "visual_theme_key", lambda: "ember")
    assert ui.Window._ensure_page_theme(owner, page, "light") is True
    assert page._torproxy_theme_signature == ("light", "ember")
    assert applied == ["light", "light"]
    assert stripped == [page, page]
    assert scoped == [(page, "light"), (page, "light")]


def test_theme_switch_profiles_sync_stages_and_updates_only_visible_local_pages():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    start = source.index("def _set_theme(self, mode, *, preference=None, visual_theme=None):")
    end = source.index("def _set_theme_preference", start)
    theme_switch = source[start:end]

    assert "snapshot_ms" in theme_switch
    assert "motion_preference_ms" in theme_switch
    assert "motion_allowed = system_animations_enabled() if transition_requested else False" in theme_switch
    assert "def _apply_theme_change(" in theme_switch
    assert "self._cancel_theme_reveal()" in theme_switch
    assert "ThemeCrossfade(" in theme_switch
    assert "self._theme_reveal = overlay" in theme_switch
    assert "overlay.finished.connect(" in theme_switch
    assert "QTimer.singleShot(" in theme_switch
    assert "new_snapshot = self.grab()" in theme_switch
    assert "overlay.set_new_snapshot(new_snapshot)" in theme_switch
    assert "overlay.start()" in theme_switch
    assert "crossfade_started_ms" in theme_switch
    assert "app_stylesheet_ms" not in theme_switch
    assert "app.setStyleSheet(" not in theme_switch
    assert "local_styles_ms" in theme_switch
    assert "logger.info(" in theme_switch
    assert "if getattr(self, \"_theme_reveal\", None) is None:" not in theme_switch
    assert "self._apply_local_theme_styles(mode, force=True)" in theme_switch
    assert "_apply_local_theme_styles_async(" not in source

    visible_start = source.index("def _ensure_visible_theme_pages(")
    visible_end = source.index("\n    def ", visible_start + 10)
    visible_pages = source[visible_start:visible_end]
    assert "for page in self._theme_pages()" in visible_pages
    assert "if page is None or not page.isVisible():" in visible_pages
    assert "self._ensure_page_theme(page, mode, force=force)" in visible_pages

    shell_start = source.index("def _apply_shell_styles(self, mode=None):")
    shell_end = source.index("def _sync_tray_menu_theme", shell_start)
    shell = source[shell_start:shell_end]
    assert "desktop_theme_overrides(mode)" in shell
    assert "scoped_shell_stylesheet = desktop_theme_overrides(mode) + shell_stylesheet" in shell
    assert "shell_widget.setStyleSheet(scoped_shell_stylesheet)" in shell
    assert "self.setStyleSheet(" not in shell

    local_styles_start = source.index(
        "def _apply_local_theme_styles(self, mode, *, force: bool = False):"
    )
    local_styles_end = source.index("\n    def ", local_styles_start + 10)
    local_styles = source[local_styles_start:local_styles_end]
    assert "self._apply_shell_styles(mode)" in local_styles
    assert "self._ensure_visible_theme_pages(mode, force=force)" in local_styles
    assert "self._apply_visible_dialog_themes(mode)" in local_styles
    assert "self._sync_window_system_menu_theme(mode)" in local_styles
    assert "self._sync_tray_menu_theme(mode)" in local_styles

    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    assert "widget.setAutoFillBackground(False)" in settings_source
    assert "widget.setAutoFillBackground(True)" not in settings_source
    assert "popup.setAutoFillBackground(True)" not in settings_source

def test_listener_port_sync_is_safe_before_ports_page_is_initialized():
    from types import SimpleNamespace
    import ui_.window.setting_window as settings

    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    constructor = source[
        source.index("    def __init__(self, parent=None):"):
        source.index("    def _create_scroll_page(")
    ]
    assert "self._listener_port_inputs: dict[str, QLineEdit] = {}" in constructor
    assert "self._listener_port_status_labels: dict[str, QLabel] = {}" in constructor

    # The Settings window may exist while its Ports page is still deferred.
    fake = SimpleNamespace(
        _listener_port_inputs={},
        _listener_port_status_labels={},
    )
    settings.SettingWindow.sync_listener_ports(
        fake,
        {
            "tor_port": 19050,
            "proxy_port": 19051,
            "dns_port": 19052,
            "control_port": 19053,
        },
    )
    assert fake._listener_port_inputs == {}
    assert fake._listener_port_status_labels == {}


def test_settings_destinations_are_initialized_on_demand():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    constructor = source[
        source.index("    def __init__(self, parent=None):"):
        source.index("    def _create_scroll_page(")
    ]
    show_event = source[
        source.index("    def showEvent(self, event):"):
        source.index("    def hideEvent(self, event):")
    ]
    request_page = source[
        source.index("    def _schedule_settings_page_initialization("):
        source.index("    def _clear_settings_page_layout(")
    ]
    initialize_page = source[
        source.index("    def _initialize_requested_settings_page("):
        source.index("    def _create_scroll_page(")
    ]
    privacy_import = source[
        source.index("    def _import_privacy_tab_module("):
        source.index("    def _on_privacy_tab_module_imported(")
    ]

    assert "self._ensure_settings_page_initialized(0)" in constructor
    assert "self.initialize_bridges_page()" not in constructor
    assert "self.initialize_second_page()" not in constructor
    assert "self.initialize_tor_services_page()" not in constructor
    assert "self.initialize_advanced_page()" not in constructor
    assert "self._settings_build_timer.timeout.connect(self._initialize_requested_settings_page)" in constructor
    assert "if self._settings_requested_page is not None:" in show_event
    assert "self._settings_build_timer.start(0)" in show_event
    assert "self._settings_requested_page = index" in request_page
    assert "if self.isVisible():" in request_page
    assert "self._settings_build_timer.start(0)" in request_page
    assert "index != self.page_setting.currentIndex()" in initialize_page
    assert "self._ensure_settings_page_initialized(index)" in initialize_page
    assert "loading.set_failed(" in source
    assert "self._clear_settings_page_layout(layout, keep_widget=loading)" in source
    assert "if index in self._settings_initialized:" in source
    assert "self._replace_settings_page_widget(" in source
    assert "stack.removeWidget(placeholder)" in source
    assert "stack.insertWidget(index, replacement)" in source
    assert "self.page_setting.replaceWidget(" not in source
    assert '0: ("ui_.window.block_host_window", "BlcokHostsWindow")' in privacy_import
    assert '1: ("ui_.window.exclude_host_window", "ExcludeHostsWindow")' in privacy_import
    assert '2: ("ui_.window.exclude_apps_window", "ExcludeAppsWindow")' in privacy_import
    assert "self._privacy_import_pool.start(" in source
    assert "self._bridge_normalize_timer" in constructor


def test_settings_navigation_builds_only_the_requested_page_and_shows_spinner(qt_app, monkeypatch):
    from PySide6.QtTest import QTest
    from ui_.window.setting_window import SettingWindow

    initialized = []

    def fake_initialize(self, index):
        initialized.append(index)
        self._remove_settings_loading_widget(index)
        self._settings_initialized.add(index)

    monkeypatch.setattr(
        SettingWindow,
        "_ensure_settings_page_initialized",
        fake_initialize,
    )
    settings = SettingWindow()
    try:
        # General is constructed immediately; every other destination remains
        # deferred until the corresponding navigation button is selected.
        assert initialized == [0]
        assert settings._settings_initialized == {0}

        settings.show()
        qt_app.processEvents()
        settings.settings_nav_buttons[3].click()

        loading = settings._settings_loading_widgets[3]
        assert settings.page_setting.currentIndex() == 3
        assert loading.isVisible()
        assert loading.progress.isVisible()
        assert initialized == [0]

        QTest.qWait(30)
        assert initialized == [0, 3]
        assert settings._settings_initialized == {0, 3}
        assert 3 not in settings._settings_loading_widgets
        assert set(settings._settings_loading_widgets) == {1, 2, 4, 5}
    finally:
        settings.close()
        settings.deleteLater()
        qt_app.processEvents()


def test_background_page_work_is_started_only_after_navigation():
    repository = Path(__file__).resolve().parents[1]
    updater = (repository / "src/ui_/window/updater_window.py").read_text(encoding="utf-8")
    tunnel = (repository / "src/ui_/window/tunnel_window.py").read_text(encoding="utf-8")
    custom = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")
    developer = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")
    stats = (repository / "src/ui_/window/statistics_window.py").read_text(encoding="utf-8")

    assert "def showEvent(self, event):" in updater
    assert "self._bundle_scan_completed" in updater
    assert "Worker(self.manager.is_installed)" in tunnel
    assert "self._state_refresh_timer.stop()" in tunnel
    assert "Worker(self._proxy._ensure_tor_service_pool)" in custom
    assert "self._health_refresh_timer.stop()" in custom
    service_operation = custom[custom.index("    def _service_operation("):custom.index("    def _request_service_stop(")]
    assert "_request_pool_restore()" in service_operation
    assert "_pool(create=True)" not in service_operation
    assert "Worker(self._collect_dashboard_snapshot)" in developer
    assert "self._timer.stop()" in developer
    card_refresh = developer[developer.index("    def _refresh_cached_service_cards("):developer.index("    def _rebuild_service_cards(")]
    assert "self._refresh_traffic_metrics(self._last_traffic_snapshots)" in card_refresh
    assert "Worker(" in stats and "self._load_history_snapshot" in stats
    assert "self._sync_session_tracker()" in stats



def test_startup_defers_global_hotkeys_and_browser_dialog_import():
    repository = Path(__file__).resolve().parents[1]
    deferred_source = (repository / "src/ui_/window/mixins/deferred_pages.py").read_text(encoding="utf-8")
    proxy_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    main_source = (repository / "src" / "torproxy" / "application.py").read_text(encoding="utf-8")

    assert "self.hotkey_manager.start()" not in deferred_source
    assert "def start_deferred_startup" in deferred_source
    assert "QThreadPool.globalInstance().start(worker)" in deferred_source
    assert "QTimer.singleShot(0, win.start_deferred_startup)" in main_source
    preflight = proxy_source[
        proxy_source.index("    def _check_ports_worker(self):"):
        proxy_source.index("    def _request_stop_services(", proxy_source.index("    def _check_ports_worker(self):"))
    ]
    assert 'self.tor.update_path(CONFIG["tor_path"], verify=True)' in preflight
    module_source = proxy_source.split("class ProxyWindow(", 1)[0]
    assert "from ui_.window.open_browser_dialog import OpenBrowserDialog" not in module_source
    browser_method = proxy_source[
        proxy_source.index("    def open_browser_dialog(self):"):
        proxy_source.index("    def whatismyip_clicked(self):")
    ]
    assert "from ui_.window.open_browser_dialog import OpenBrowserDialog" in browser_method


def test_home_tunnel_summary_uses_background_status_snapshot():
    repository = Path(__file__).resolve().parents[1]
    proxy_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    start = proxy_source.index("    def _update_tunnel_hint(self):")
    end = proxy_source.index("    def toggle_system_tunnel(self):", start)
    summary = proxy_source[start:end]

    assert "manager.status()" not in summary
    assert "_system_tunnel_home_snapshot" in summary
    assert "_refresh_system_tunnel_status_async()" in summary



def test_home_address_and_port_copy_updates_the_copy_button_feedback(qt_app):
    from ui_.window.proxy_window import ProxyWindow

    class _Feedback:
        _home_endpoint_values = {
            "http": {"host": "127.0.0.1", "port": "8118"}
        }

        def __init__(self):
            self.feedback = []

        def _show_home_endpoint_copy_feedback(self, key, *, copied_item="endpoint"):
            self.feedback.append((key, copied_item))

    fake = _Feedback()
    clipboard = qt_app.clipboard()

    ProxyWindow._copy_home_endpoint_part(fake, "http", "host")
    assert clipboard.text() == "127.0.0.1"
    assert fake.feedback == [("http", "address")]

    ProxyWindow._copy_home_endpoint_part(fake, "http", "port")
    assert clipboard.text() == "8118"
    assert fake.feedback[-1] == ("http", "port")


def test_open_browser_home_button_stays_checked_while_dialog_is_open(qt_app, monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QPushButton
    from ui_.window import open_browser_dialog as browser_dialog_module
    from ui_.window.proxy_window import ProxyWindow

    button = QPushButton("Open Browser")
    button.setCheckable(True)
    fake = SimpleNamespace(
        running=True,
        connected=True,
        proxy=SimpleNamespace(is_running=True, port=45555),
        btn_open_browser=button,
    )

    class _Dialog:
        def __init__(self, parent, *, proxy_port):
            assert parent is fake
            assert proxy_port == 45555

        def exec(self):
            assert button.isChecked() is True
            return 0

    monkeypatch.setattr(browser_dialog_module, "OpenBrowserDialog", _Dialog)

    ProxyWindow.open_browser_dialog(fake)

    assert button.isChecked() is False

def test_developer_tor_copy_url_is_icon_only_next_to_qr_and_title_is_not_clipped(qt_app):
    from PySide6.QtWidgets import QPushButton
    from ui_.window.onion_hosting_page import OnionHostingPage

    class FakeOnionManager:
        pass

    manager = FakeOnionManager()

    class FakeProxy:
        def _ensure_onion_hosting_manager(self):
            return manager

    page = OnionHostingPage(FakeProxy())
    page._timer.stop()
    card = None
    try:
        page._apply_theme("dark")
        service = {
            "id": "copy-url-test",
            "display_name": "Copy URL test",
            "local_host": "127.0.0.1",
            "local_port": 8000,
            "onion_port": 80,
            "persistent": True,
            "access_mode": "public",
            "running": False,
            "error": None,
            "address": "abcdefghijklmnop.onion",
        }
        card = page._service_card(service)

        copy_button = card.findChild(QPushButton, "onionCopyUrlButton")
        qr_button = card.findChild(QPushButton, "onionQrButton")
        assert copy_button is not None
        assert qr_button is not None
        assert copy_button.text() == ""
        assert copy_button.accessibleName() == "Copy Onion address"
        assert copy_button.toolTip() == "Copy Onion address"
        assert copy_button.isEnabled()

        address_row = card.layout().itemAt(1).layout()
        row_widgets = [
            address_row.itemAt(index).widget()
            for index in range(address_row.count())
            if address_row.itemAt(index).widget() is not None
        ]
        assert row_widgets[-2:] == [copy_button, qr_button]

        actions = card.layout().itemAt(card.layout().count() - 1).layout()
        assert all(
            actions.itemAt(index).widget() is not copy_button
            for index in range(actions.count())
        )

        copy_button.click()
        assert qt_app.clipboard().text() == "http://abcdefghijklmnop.onion"
        assert page.status_label.text() == "Onion URL copied."

        # Simulate a runtime text-scale increase: the title must reserve
        # enough width for the full glyph bounds, including the final "r".
        page.page_title.setStyleSheet("font-size: 26px; font-weight: 800;")
        qt_app.processEvents()
        title_bounds = page.page_title.fontMetrics().boundingRect(
            page.page_title.text()
        )
        assert page.page_title.minimumWidth() >= title_bounds.width() + 10
    finally:
        if card is not None:
            card.deleteLater()
        page.deleteLater()
        qt_app.processEvents()



def test_developer_tor_runtime_and_service_icons_follow_every_visual_theme(qt_app, monkeypatch):
    import ui_.window.onion_hosting_page as onion_page
    from config import CONFIG
    from ui_.window.design import desktop_palette
    from ui_.window.onion_hosting_page import OnionHostingPage

    original_icon = onion_page.qta.icon
    calls = []

    def tracked_icon(name, *args, **kwargs):
        calls.append((name, kwargs.get("color")))
        return original_icon(name, *args, **kwargs)

    monkeypatch.setattr(onion_page.qta, "icon", tracked_icon)

    class FakeOnionManager:
        pass

    class FakeProxy:
        def _ensure_onion_hosting_manager(self):
            return FakeOnionManager()

    page = OnionHostingPage(FakeProxy())
    page._timer.stop()
    try:
        # Build a real service card, including private-key, address, copy,
        # QR and per-service action icons.
        page._apply_theme("dark")
        service = {
            "id": "theme-icon-test",
            "display_name": "Theme icon test",
            "local_host": "127.0.0.1",
            "local_port": 8000,
            "onion_port": 80,
            "persistent": True,
            "access_mode": "private",
            "running": False,
            "error": None,
            "address": "abcdefghijklmnop.onion",
        }
        before_card = len(calls)
        card = page._service_card(service)
        assert card is not None
        dark = desktop_palette("dark")
        card_calls = calls[before_card:]

        for icon_name in (
            "fa6s.copy",
            "fa6s.qrcode",
            "fa6s.play",
            "fa6s.key",
            "fa6s.arrow-up-right-from-square",
            "fa6s.chart-line",
            "fa6s.arrows-rotate",
            "fa6s.pen",
            "fa6s.trash-can",
        ):
            expected_color = dark.accent if icon_name in {"fa6s.copy", "fa6s.qrcode"} else dark.text
            assert (icon_name, expected_color) in card_calls

        # Stop runtime must use the same foreground as its button text.
        # Existing cards must be recolored on mode and visual-theme changes.
        for mode, visual_theme in (
            ("dark", "violet"),
            ("light", "violet"),
            ("dark", "lagoon"),
            ("dark", "ember"),
            ("dark", "glacier"),
        ):
            monkeypatch.setitem(CONFIG, "visual_theme", visual_theme)
            palette = desktop_palette(mode, visual_theme)
            before_theme = len(calls)
            page._apply_theme(mode)
            themed_calls = calls[before_theme:]

            assert ("fa6s.stop", palette.text) in themed_calls
            assert ("fa6s.play", palette.text) in themed_calls
            assert ("fa6s.key", palette.text) in themed_calls
            assert ("fa6s.copy", palette.accent) in themed_calls
            assert ("fa6s.qrcode", palette.accent) in themed_calls
            assert ("fa6s.file-lines", palette.accent) in themed_calls
            assert ("fa6s.plus", "#ffffff") in themed_calls

            # Cards created after a theme switch inherit that palette at once.
            before_new_card = len(calls)
            extra_card = page._service_card({**service, "id": f"theme-icon-{visual_theme}-{mode}"})
            new_card_calls = calls[before_new_card:]
            assert ("fa6s.play", palette.text) in new_card_calls
            assert ("fa6s.copy", palette.accent) in new_card_calls
            extra_card.deleteLater()
            qt_app.processEvents()
    finally:
        page.deleteLater()
        qt_app.processEvents()


def test_tor_instance_dashboards_show_persistent_process_identity():
    repository = Path(__file__).resolve().parents[1]
    developer_page = (
        repository / "src/ui_/window/onion_hosting_page.py"
    ).read_text(encoding="utf-8")
    services_page = (
        repository / "src/ui_/window/tor_services_page.py"
    ).read_text(encoding="utf-8")

    assert 'pid = runtime.get("pid")' in developer_page
    assert 'runtime.get("process_identity_verified")' in developer_page
    assert 'process_pid = item.get("pid")' in services_page
    assert 'item.get("process_identity_verified")' in services_page
    assert 'pid_suffix = f" · PID {process_pid} ({identity_label})"' in services_page



def test_shutdown_closes_empty_isolated_tor_pool_health_monitor():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    start = source.index("    def _stop_independent_tor_runtimes_worker(")
    end = source.index("    def _on_application_exit_tor_cleanup_finished(", start)
    shutdown = source[start:end]

    assert "service_ids = tuple(pool.service_ids)" in shutdown
    assert "if not service_ids:" in shutdown
    assert "return [], [], True" in shutdown
    assert "custom_messages, custom_errors, services_stopped = custom_future.result()" in shutdown
    assert "if services_stopped and not errors:" in shutdown
    assert "pool.close()" in shutdown
    assert shutdown.index("if services_stopped and not errors:") < shutdown.index("pool.close()")



def test_shutdown_failure_status_uses_tor_child_identity_not_launcher_liveness():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    start = source.index("    def _on_services_stop_failed(")
    end = source.index("    def ", start + 10)
    handler = source[start:end]

    assert "identity_available = callable(identity_getter)" in handler
    assert 'process_verified = bool(identity.get("verified"))' in handler
    assert "process_alive = process.poll() is None" in handler
    assert 'process_alive and process_verified and manager_state == "ready"' in handler


def test_help_scrollbar_stays_on_right_while_content_is_persian_rtl():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/shortcuts_window.py").read_text(encoding="utf-8")

    assert 'scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)' in source
    assert 'scroll_content.setLayoutDirection(direction)' in source


def test_dynamic_tunnel_and_statistics_states_use_stable_localized_text():
    repository = Path(__file__).resolve().parents[1]
    tunnel_source = (repository / "src/ui_/window/tunnel_window.py").read_text(encoding="utf-8")
    stats_source = (repository / "src/ui_/window/statistics_window.py").read_text(encoding="utf-8")

    assert 'set_localized_text(self.btn_start_stop, "Waiting for Tor")' in tunnel_source
    assert 'set_localized_text(self.btn_start_stop, "TorProxy is busy")' in tunnel_source
    assert 'set_localized_text(self.connection_state, label)' in stats_source
    assert '_torproxy_i18n_source_text' in stats_source


def test_system_animation_preference_is_read_before_theme_reveal(monkeypatch):
    import ui_.window.theme as theme

    monkeypatch.setattr(theme, "_windows_animations_enabled", lambda: False)
    assert theme.system_animations_enabled("win32") is False

    monkeypatch.setattr(theme, "_read_desktop_setting", lambda _command: "false")
    monkeypatch.setenv("GTK_ENABLE_ANIMATIONS", "")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    assert theme.system_animations_enabled("linux") is False

    monkeypatch.setattr(theme, "_read_desktop_setting", lambda _command: "true")
    assert theme.system_animations_enabled("linux") is True


def test_theme_reveal_is_gated_by_system_animation_preference():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    start = source.index("def _set_theme(self, mode,")
    end = source.index("def _set_language(self, language):", start)
    method = source[start:end]

    assert "motion_allowed = system_animations_enabled() if transition_requested else False" in method
    assert "self._cancel_theme_reveal()" in method
    assert "overlay.start()" in method
    assert "QTimer.singleShot(" in method
    assert "should_animate = (" in method
    assert "and motion_allowed" in method
    apply_theme = source[source.index("def _apply_theme_change(") : source.index("def _set_language(self, language):")]
    assert "_apply_local_theme_styles(mode, force=True)" in apply_theme
    assert "overlay.start()" in apply_theme
    assert "def _apply_theme_change(" in source


def test_theme_motion_detection_supports_gnome_and_kde_preferences(monkeypatch):
    import ui_.window.theme as theme

    monkeypatch.setenv("GTK_ENABLE_ANIMATIONS", "")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("KDE_FULL_SESSION", "true")
    values = iter(("", "0"))
    monkeypatch.setattr(theme, "_read_desktop_setting", lambda _command: next(values))
    assert theme.system_animations_enabled("linux") is False


def test_kde_animation_preference_takes_precedence_over_gsettings(monkeypatch):
    import ui_.window.theme as theme

    monkeypatch.setenv("GTK_ENABLE_ANIMATIONS", "")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("KDE_FULL_SESSION", "true")

    def read_preference(command):
        if command[0] == "kreadconfig6":
            return "0"
        if command[0] == "gsettings":
            return "true"
        return ""

    monkeypatch.setattr(theme, "_read_desktop_setting", read_preference)
    assert theme.system_animations_enabled("linux") is False


def test_settings_theme_styles_combo_popups_and_numeric_inputs_in_light_mode():
    repository = Path(__file__).resolve().parents[1]
    settings_source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    dialog_source = (repository / "src/ui_/window/dialogs.py").read_text(encoding="utf-8")
    developer_source = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")
    custom_source = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")

    assert "QComboBox, QAbstractSpinBox" in settings_source
    assert "QComboBox QAbstractItemView, QAbstractItemView" in settings_source
    assert "QPalette.ColorRole.PlaceholderText" in settings_source
    assert "QPalette.ColorRole.AlternateBase" not in settings_source
    assert "popup.setPalette(palette)" not in settings_source
    assert "widget.setAutoFillBackground(False)" in settings_source
    assert "QComboBox QAbstractItemView, QAbstractItemView" in dialog_source
    assert "QComboBox::drop-down" in dialog_source
    assert "QComboBox QAbstractItemView, QAbstractItemView" in developer_source
    assert "def apply_input_theme(self) -> None:" in dialog_source
    assert "QAbstractSpinBox::up-button" in dialog_source
    assert "popup.setAutoFillBackground(True)" in dialog_source
    assert "self.apply_input_theme()" in developer_source
    assert "self.apply_input_theme()" in custom_source
    assert "background: palette(base)" not in developer_source
    # Custom Tor Settings are built lazily; reapply the page theme after construction.
    assert "initializer is not None and index != 0:" in settings_source
    assert "self.apply_theme(CONFIG[\"mode\"])" in settings_source


def test_developer_tor_has_no_permanent_explanatory_footer():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")
    translations = (repository / "src/ui_/window/i18n.py").read_text(encoding="utf-8")

    assert 'self.status_label = QLabel("", self.body_host)' in source
    assert "self.status_label.hide()" in source
    assert "def _set_status_message(self, message: str) -> None:" in source
    assert "self.status_label.setVisible(bool(value))" in source
    assert "Developer Tor has its own process and settings" not in source
    assert "Developer Tor has its own process and settings" not in translations
    assert "def refresh_localized_geometry(self) -> None:" not in source


def test_system_tunnel_action_reserves_width_for_every_status_and_language():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")

    assert "def _reserve_state_width(self) -> None:" in source
    assert 'for language in ("en", "fa")' in source
    assert "self.setFixedWidth(max(112, text_width + self.iconSize().width() + 42))" in source
    assert "if action_button.text() != action_text:" in source
    assert "if action_button._icon_name != action_icon:" in source


def test_maximize_restore_icons_survive_localized_tooltip_updates(qt_app):
    from PySide6.QtWidgets import QMainWindow
    from ui_.window.custom_titlebar import CustomTitleBar

    class _TitleBarHost(QMainWindow):
        def hide_to_tray(self):
            self.hide()

    parent = _TitleBarHost()
    titlebar = CustomTitleBar(parent)
    try:
        # Normal state: the maximize icon is present and the button remains icon-only.
        titlebar._sync_maximize_button()
        assert not titlebar.btn_max.icon().isNull()
        assert titlebar.btn_max.text() == ""
        assert titlebar.btn_max.toolTip()

        # Maximized state: switching to the restore glyph must not add button text.
        parent.showMaximized()
        titlebar._sync_maximize_button()
        qt_app.processEvents()
        assert parent.isMaximized()
        assert not titlebar.btn_max.icon().isNull()
        assert titlebar.btn_max.text() == ""
        assert titlebar.btn_max.toolTip()

        # Returning to normal restores the maximize glyph without changing layout.
        parent.showNormal()
        titlebar._sync_maximize_button()
        qt_app.processEvents()
        assert not parent.isMaximized()
        assert not titlebar.btn_max.icon().isNull()
        assert titlebar.btn_max.text() == ""
    finally:
        titlebar.close()
        parent.close()
        titlebar.deleteLater()
        parent.deleteLater()
        qt_app.processEvents()



def test_window_frame_overlay_tracks_parent_size_theme_and_disabled_state(qt_app):
    from PySide6.QtWidgets import QWidget
    from ui import WindowFrameOverlay

    parent = QWidget()
    parent.resize(420, 300)
    overlay = WindowFrameOverlay(parent)
    try:
        parent.show()
        qt_app.processEvents()
        assert overlay.geometry() == parent.rect()

        overlay.set_border(4, "light", square_edges={"left", "top"})
        assert overlay._border_width == 4
        assert overlay._border_color.name() == "#78869a"
        assert overlay._corner_radius == 8.0
        assert overlay._square_edges == frozenset({"left", "top"})
        assert overlay.geometry() == parent.rect()

        parent.resize(640, 360)
        qt_app.processEvents()
        assert overlay.geometry() == parent.rect()

        overlay.set_border(0, "dark", square_edges=set())
        assert overlay._border_width == 0
        assert overlay.isHidden()

        overlay.set_border(4, "dark", square_edges=set())
        assert overlay._border_width == 4
        assert not overlay.isHidden()
    finally:
        parent.close()
        parent.deleteLater()
        qt_app.processEvents()


def test_window_frame_renders_one_smooth_continuous_ring_with_transparent_interior(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QWidget
    from ui import WindowFrameOverlay

    parent = QWidget()
    parent.resize(180, 140)
    overlay = WindowFrameOverlay(parent)
    try:
        parent.show()
        overlay.set_border(3, "dark", square_edges=())
        qt_app.processEvents()

        image = QImage(
            parent.size(),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        overlay.render(image)

        assert image.pixelColor(90, 70).alpha() == 0
        assert image.pixelColor(90, 1).alpha() > 0
        assert image.pixelColor(0, 0).alpha() == 0
        assert image.pixelColor(10, 0).alpha() > 0
        assert image.pixelColor(0, 10).alpha() > 0
    finally:
        parent.close()
        parent.deleteLater()
        qt_app.processEvents()


def test_window_frame_corner_radii_mirror_the_whole_window_dwm_policy():
    from ui import WindowFrameOverlay

    assert WindowFrameOverlay._normalize_square_edges({"left"}) == frozenset({"left"})
    assert WindowFrameOverlay._corner_radii_for_edges(set(), 8.0) == {
        "top_left": 8.0,
        "top_right": 8.0,
        "bottom_right": 8.0,
        "bottom_left": 8.0,
    }
    # DWM's corner preference applies to the whole HWND. Contact with any
    # monitor edge therefore switches the custom outline to the same all-square
    # state, avoiding a native-square/custom-rounded mismatch at the opposite side.
    for edges in (
        {"left"},
        {"top"},
        {"right"},
        {"bottom"},
        {"top", "left"},
        {"top", "right"},
        {"bottom", "left"},
        {"bottom", "right"},
    ):
        assert WindowFrameOverlay._corner_radii_for_edges(edges, 8.0) == {
            "top_left": 0.0,
            "top_right": 0.0,
            "bottom_right": 0.0,
            "bottom_left": 0.0,
        }




def test_window_frame_inner_corner_radius_tracks_border_inset():
    from ui import WindowFrameOverlay

    for width, expected_inner_radius in ((1, 7.0), (4, 4.0), (8, 0.0)):
        corners = WindowFrameOverlay._corner_radii_for_edges(set(), 8.0)
        assert {
            name: max(0.0, value - float(width))
            for name, value in corners.items()
        } == {
            "top_left": expected_inner_radius,
            "top_right": expected_inner_radius,
            "bottom_right": expected_inner_radius,
            "bottom_left": expected_inner_radius,
        }


def test_window_frame_hard_edges_mirror_the_whole_window_dwm_policy():
    from ui import Window

    all_edges = {"left", "right", "top", "bottom"}
    assert Window._window_frame_hard_edges(set()) == set()
    assert Window._window_frame_hard_edges({"left"}) == all_edges
    assert Window._window_frame_hard_edges({"right", "top"}) == all_edges
    assert Window._window_frame_hard_edges(
        {"left", "right", "top", "bottom"}
    ) == all_edges

    # A successful but empty DWM result is authoritative: a stale Qt geometry
    # estimate must not invent an edge and switch the global native corner mode.
    assert Window._window_frame_hard_edges(set(), {"top", "left"}) == set()
    assert Window._window_frame_hard_edges({"left"}, {"top"}) == all_edges

    # When DWM cannot provide bounds (None), Qt is the only available fallback.
    assert Window._window_frame_hard_edges(None, {"bottom"}) == all_edges
    assert Window._window_frame_hard_edges(None, {"right", "top"}) == all_edges

    assert Window._native_snap_edge_tolerance(1.0) == 12
    assert Window._native_snap_edge_tolerance(1.25) == 15
    assert Window._native_snap_edge_tolerance(1.5) == 18
    assert Window._native_snap_edge_tolerance(2.0) == 24




def test_full_screen_and_maximized_windows_hide_outer_frame_and_restore_after_exit():
    from ui import Window

    assert Window._window_frame_visible_width(1, full_screen=False) == 1
    assert Window._window_frame_visible_width(4, full_screen=False) == 4
    assert Window._window_frame_visible_width(8, full_screen=False) == 8
    assert Window._window_frame_visible_width(4, full_screen=True) == 0
    assert Window._window_frame_visible_width(4, full_screen=False, maximized=True) == 0
    assert Window._window_frame_visible_width(0, full_screen=True) == 0
    assert Window._window_frame_visible_width(4, full_screen=False, maximized=False) == 4
    assert Window._window_frame_visible_width(99, full_screen=False) == 8
    assert Window._window_frame_visible_width(-5, full_screen=False) == 0


def test_window_frame_border_and_corner_styles_have_no_overlapping_child_patches():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/widgets/overlays.py").read_text(encoding="utf-8")

    assert "class _WindowFrameSegment" not in source
    assert "class WindowFrameOverlay(QWidget)" in source
    assert "ring.addPath(self._rounded_rectangle_path(inner, inner_radii))" in source
    assert "self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)" in source
    assert "QRegion" not in source


def test_glass_island_uses_one_outline_and_no_inner_control_border_dots():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/widgets/chrome.py").read_text(encoding="utf-8")
    shell_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    glass = source[
        source.index("class GlassIsland"):
        source.index("class _ReleaseSafeButton")
    ]
    assert "painter.drawPath(capsule)" in glass
    assert "painter.fillPath(outer_path, outline)" not in glass
    assert "QGraphicsDropShadowEffect(corner)" not in source
    assert "border: none; border-radius: 17px;" in shell_source
    assert "border: 1px solid {island_border}" not in shell_source


def test_snap_corner_detection_prefers_visible_frame_bounds_and_avoids_resize_gutter_false_positives():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    helper = source[
        source.index("def _native_window_square_edges"):
        source.index("def _apply_window_frame_border")
    ]
    dwm = source[
        source.index("def _apply_native_window_corners"):
        source.index("def _screen_for_geometry")
    ]

    assert "GetWindowRect" in helper
    assert "MonitorFromRect" in helper
    assert "GetMonitorInfoW" in helper
    assert "rcWork" in helper
    assert "_DWMWA_EXTENDED_FRAME_BOUNDS" in helper
    assert "self._native_dwm_get_window_attribute" in helper
    assert "return visible_edges" in helper
    assert "return fallback_edges" in helper
    assert "if native_edges is not None:" in helper
    assert "return self._window_frame_hard_edges(native_edges)" in helper
    assert "return self._window_frame_hard_edges(None, logical_edges)" in helper
    assert "native_edges if native_edges is not None else logical_edges" in source
    assert 'return (\n            {"left", "right", "top", "bottom"}\n            if valid_edges' in source
    assert "native_preference = 1  # DWMWCP_DONOTROUND" in dwm
    assert "native_preference = 2  # DWMWCP_ROUND" in dwm

    from PySide6.QtCore import QRect
    from ui import Window

    work_area = QRect(0, 0, 1920, 1080)
    # A true work-area edge remains a Snap signal; a near-edge floating window
    # must not be forced square merely because it sits a few pixels away.
    assert Window._snapped_window_edges(QRect(0, 0, 960, 540), work_area, tolerance=3) == {"left", "top"}
    assert Window._snapped_window_edges(QRect(5, 0, 960, 540), work_area, tolerance=3) == {"top"}




def test_bridge_editor_normalization_preserves_caret_selection_and_scroll(qt_app):
    from PySide6.QtGui import QTextCursor
    from PySide6.QtWidgets import QTextEdit
    from ui_.window.setting_window import SettingWindow

    editor = QTextEdit()
    editor.resize(340, 110)
    old_text = "\n".join(
        (
            f"obfs4 192.0.2.{index}:443 "
            "0123456789ABCDEF0123456789ABCDEF01234567 cert=abc iat-mode=0   "
        )
        for index in range(1, 16)
    )
    new_text = "\n".join(line.rstrip() for line in old_text.splitlines())
    assert new_text != old_text
    editor.setPlainText(old_text)
    editor.show()
    qt_app.processEvents()

    cursor = editor.textCursor()
    cursor.setPosition(old_text.index("192.0.2.12") + 7)
    cursor.setPosition(
        cursor.position() + 4,
        QTextCursor.MoveMode.KeepAnchor,
    )
    editor.setTextCursor(cursor)
    editor.verticalScrollBar().setValue(
        max(0, editor.verticalScrollBar().maximum() // 2)
    )
    old_position = cursor.position()
    old_anchor = cursor.anchor()
    old_scroll = editor.verticalScrollBar().value()

    SettingWindow._replace_bridge_editor_text_preserving_state(
        editor, old_text, new_text
    )

    restored = editor.textCursor()
    assert editor.toPlainText() == new_text
    assert restored.position() == SettingWindow._map_bridge_cursor_position(
        old_text, new_text, old_position
    )
    assert restored.anchor() == SettingWindow._map_bridge_cursor_position(
        old_text, new_text, old_anchor
    )
    assert editor.verticalScrollBar().value() == old_scroll
    editor.close()
    editor.deleteLater()
    qt_app.processEvents()


def test_bridge_cursor_offset_mapping_tracks_cursor_through_whitespace_normalization():
    from ui_.window.setting_window import SettingWindow

    old_text = "bridge-one  \n   bridge-two   "
    new_text = "bridge-one\nbridge-two"
    assert SettingWindow._map_bridge_cursor_position(
        old_text, new_text, len(old_text)
    ) == len(new_text)

    old_position = old_text.index("bridge-two") + len("bridge")
    new_position = new_text.index("bridge-two") + len("bridge")
    assert SettingWindow._map_bridge_cursor_position(
        old_text, new_text, old_position
    ) == new_position


def test_settings_and_help_follow_language_without_changing_global_app_direction():
    repository = Path(__file__).resolve().parents[1]
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    help_page = (repository / "src/ui_/window/shortcuts_window.py").read_text(encoding="utf-8")
    app = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    i18n = (repository / "src/ui_/window/i18n.py").read_text(encoding="utf-8")

    assert "def refresh_localized_geometry(self) -> None:" in settings
    assert 'CONFIG.get("language", "en")' in settings
    assert "self.setLayoutDirection(direction)" in settings
    assert "self.page_setting.setLayoutDirection(direction)" in settings
    assert "for layout in self.findChildren(QHBoxLayout):" in settings
    assert "QLineEdit, QTextEdit, QAbstractSpinBox, QComboBox" in settings
    assert "widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)" in settings
    assert 'scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)' in settings
    assert 'scroll.verticalScrollBar().setLayoutDirection(' in settings
    assert "if isinstance(widget, QScrollArea):" in settings
    assert "def refresh_localized_geometry(self):" in help_page
    assert "self.setLayoutDirection(direction)" in help_page
    assert "self._lock_layout_directions(content_layout)" in help_page
    assert "keep_left_to_right = layout.objectName() in {" in help_page
    assert '"shortcutsKeycapsLayout"' in help_page
    assert "scroll.verticalScrollBar().setLayoutDirection(" in help_page
    assert "for label in self.findChildren(QLabel):" in help_page
    assert "app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)" in i18n
    assert "for page in (settings, getattr(self, \"shortcutsWidget\", None)):" in app
    assert "refresh_direction()" in app

def test_settings_lazy_tabs_reapply_the_selected_language_direction_after_creation():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    lazy_page = source[
        source.index("def _ensure_settings_page_initialized"):
        source.index("def _set_settings_page")
    ]
    assert "self.refresh_localized_geometry()" in lazy_page
    selected_page = source[
        source.index("def _set_settings_page"):
        source.index("def show_blocked_hosts")
    ]
    assert "self.refresh_localized_geometry()" in selected_page

def test_automatic_proxy_settings_link_targets_the_proxy_section_not_general():
    repository = Path(__file__).resolve().parents[1]
    home = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    app = (repository / "src" / "ui.py").read_text(encoding="utf-8")

    assert 'open_subpage(3, "chk_system_proxy_auto")' in home
    assert "def _show_settings_subpage(" in app
    assert "def _apply_pending_settings_navigation(" in app
    assert "self._apply_pending_settings_navigation()" in app
    assert "PROXY_PAGE_INDEX = 3" in settings
    assert "select_general(0)" not in home


def test_global_tor_log_limit_is_configurable_and_covers_every_runtime():
    repository = Path(__file__).resolve().parents[1]
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    config = (repository / "src/config.py").read_text(encoding="utf-8")
    limits = (repository / "src/torproxy/log_limits.py").read_text(encoding="utf-8")
    manager = (repository / "src/torproxy/tor_manager.py").read_text(encoding="utf-8")
    dialog = (repository / "src/ui_/window/tor_log_dialog.py").read_text(encoding="utf-8")

    assert '"tor_log_max_mb": 50' in config
    assert "CURRENT_CONFIG_SCHEMA" in config
    assert '"schema_version": CURRENT_CONFIG_SCHEMA' in config
    assert "not 1 <= tor_log_max_mb <= 1024" in config
    tor_page = settings[
        settings.index("    def initialize_tor_page(self):"):
        settings.index("    def initialize_bridges_page(self):")
    ]
    assert "self.initialize_tor_log_storage_settings()" in tor_page
    storage = settings[
        settings.index("    def initialize_tor_log_storage_settings(self):"):
        settings.index("    def initialize_bridges_page(self):")
    ]
    assert 'setObjectName("torLogMaxSize")' in storage
    assert "setRange(1, 1024)" in storage
    assert 'setSuffix(" MB")' in storage
    assert "def _collect_tor_log_managers" in settings
    collect = settings[
        settings.index("    def _collect_tor_log_managers"):
        settings.index("    @staticmethod\n    def _apply_tor_log_limit_worker")
    ]
    assert 'getattr(runner, "_backend_managers"' in collect
    assert "pool.service_ids" in collect
    assert "pool.get(service_id)" in collect
    assert "onion_hosting_manager" in collect
    assert "def apply_tor_log_limit" in limits
    assert "tor-workers" in limits and "tor-services" in limits and "developer-tor" in limits
    assert "append_bounded_log_chunk" in manager
    assert '"stdout": subprocess.PIPE' in manager
    assert "QThreadPool(self)" in dialog
    assert 'self._queue_read("initial", read_log_snapshot' in dialog


def test_bridges_are_a_lazy_independent_settings_destination():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    tor_page = source[
        source.index("    def initialize_tor_page(self):"):
        source.index("    def initialize_bridges_page(self):")
    ]
    assert "BRIDGES_PAGE_INDEX = 2" in source
    assert "PROXY_PAGE_INDEX = 3" in source
    assert "self.bridges_page, self.bridges_page_layout = self._create_scroll_page()" in source
    assert "self.BRIDGES_PAGE_INDEX: self.initialize_bridges_page" in source
    assert "self.initialize_bridges_page()" not in tor_page
    assert "self.initialize_tor_services_page()" in tor_page
    assert "self.initialize_tor_bundle_trust_settings()" in tor_page


def test_top_menu_compacts_controls_in_notification_exit_status_order(qt_app):
    from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget
    from ui import TopMenuBar, TopNotificationButton, TopStatusButton

    class ExitButton(QPushButton):
        def __init__(self, parent=None):
            super().__init__("Exit", parent)
            self._compact = False
            self.setFixedSize(self.fullWidthHint(), 34)

        def fullWidthHint(self):
            return 76

        def setCompact(self, compact):
            self._compact = bool(compact)
            self.setFixedSize(34 if self._compact else self.fullWidthHint(), 34)
            self.updateGeometry()

    menu = TopMenuBar()
    corner = QWidget(menu)
    corner_layout = QHBoxLayout(corner)
    status = TopStatusButton(corner)
    notifications = TopNotificationButton(corner)
    toggle = QPushButton("Theme", corner)
    toggle.setFixedSize(34, 34)
    exit_button = ExitButton(corner)
    corner_layout.addWidget(status)
    corner_layout.addWidget(notifications)
    corner_layout.addWidget(toggle)
    corner_layout.addWidget(exit_button)
    menu.set_corner(
        corner,
        exit_button=exit_button,
        status_button=status,
        notification_button=notifications,
    )
    try:
        margins = menu._row.contentsMargins()
        early = menu._COMPACT_EARLY_MARGIN
        hysteresis = menu._HYSTERESIS
        full_required = menu._required_content_width(0)
        notification_compact_required = menu._required_content_width(1)
        exit_compact_required = menu._required_content_width(2)

        def set_available_width(width):
            menu.resize(width + margins.left() + margins.right(), 48)
            qt_app.processEvents()

        menu.show()
        qt_app.processEvents()
        menu.set_live_resize_active(True)

        set_available_width(full_required + early + hysteresis + 20)
        assert menu._compact_stage == 0

        # First give up the notification count, while Exit and status remain full.
        set_available_width(full_required + early - 1)
        assert menu._compact_stage == 1
        assert notifications.width() == 34
        assert exit_button.width() == exit_button.fullWidthHint()
        assert status.width() == status.fullWidthHint()

        # Exit is the second control to become icon-only.
        set_available_width(notification_compact_required + early - 1)
        assert menu._compact_stage == 2
        assert notifications.width() == 34
        assert exit_button.width() == 34
        assert status.width() == status.fullWidthHint()

        # Status is compacted last.
        set_available_width(exit_compact_required + early - 1)
        assert menu._compact_stage == 3
        assert notifications.width() == 34
        assert exit_button.width() == 34
        assert status.width() == 34

        # Widening restores the controls in reverse: status, Exit, notifications.
        set_available_width(exit_compact_required + early + hysteresis)
        assert menu._compact_stage == 2
        assert status.width() == status.fullWidthHint()
        assert exit_button.width() == 34
        assert notifications.width() == 34

        set_available_width(notification_compact_required + early + hysteresis)
        assert menu._compact_stage == 1
        assert status.width() == status.fullWidthHint()
        assert exit_button.width() == exit_button.fullWidthHint()
        assert notifications.width() == 34

        set_available_width(full_required + early + hysteresis)
        assert menu._compact_stage == 0
        assert status.width() == status.fullWidthHint()
        assert exit_button.width() == exit_button.fullWidthHint()
        assert notifications.width() == notifications.fullWidthHint()
    finally:
        menu.set_live_resize_active(False)
        menu.close()
        menu.deleteLater()
        qt_app.processEvents()

def test_application_log_level_is_exposed_and_applied_without_restart():
    repository = Path(__file__).resolve().parents[1]
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    config = (repository / "src" / "config.py").read_text(encoding="utf-8")
    main = (repository / "src" / "torproxy" / "application.py").read_text(encoding="utf-8")

    assert '"log_level": "INFO"' in config
    assert 'self.log_level_selector = QComboBox(logging_row)' in settings
    assert 'self._set_log_level_preference(' in settings
    assert "from torproxy.application import apply_logging_level" in settings
    assert "apply_logging_level(level)" in settings
    assert "def apply_logging_level(level_name: str) -> int:" in main
    assert "root.setLevel(level)" in main
    assert "handler.setLevel(level)" in main
    assert 'CONFIG["log_level"]' in main

def test_legacy_newnym_interval_is_not_exposed_as_an_unwired_setting():
    repository = Path(__file__).resolve().parents[1]
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    home = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    config = (repository / "src" / "config.py").read_text(encoding="utf-8")

    assert '    "newnym_interval": 0,' in config
    assert "def newnym_inp_changed" not in settings
    assert 'self.timer.setInterval(int(CONFIG["newnym_interval"] or 0))' not in home


def test_notification_button_compacts_to_icon_only_and_restores_count(qt_app):
    from ui_.widgets.chrome import TopNotificationButton

    button = TopNotificationButton()
    try:
        button.setCount("12")
        assert button.text() == "12"
        assert button.width() == button.fullWidthHint()

        button.setCompact(True)
        assert button.property("compact") is True
        assert button.width() == 34
        assert button.height() == 34
        assert button.text() == ""
        assert button._compact

        button.setCompact(False)
        assert button.property("compact") is False
        assert button.width() == button.fullWidthHint()
        assert button.text() == "12"
        assert not button._compact

        source = (Path(__file__).resolve().parents[1] / "src" / "ui.py").read_text(
            encoding="utf-8"
        )
        assert 'QPushButton#notificationButton[compact="true"]' in source
        assert "min-width: 34px; max-width: 34px;" in source
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_top_status_button_spins_only_during_starting_and_bootstrapping(qt_app, monkeypatch):
    import ui_.widgets.chrome as chrome_widgets
    from ui import TopStatusButton

    monkeypatch.setattr(chrome_widgets, "system_animations_enabled_for_status", lambda: True)
    button = TopStatusButton(None)
    try:
        button.show()
        qt_app.processEvents()

        button.set_status_state("starting")
        assert button._spinner_timer.isActive()
        first_angle = button._spinner_angle
        button._advance_spinner()
        assert button._spinner_angle == (
            first_angle + button._SPINNER_STEP_DEGREES
        ) % 360

        button.set_status_state("bootstrapping")
        assert button._spinner_timer.isActive()
        button.set_status_state("ready")
        assert not button._spinner_timer.isActive()

        button.set_status_state("stopped")
        assert not button._spinner_timer.isActive()
        assert button._current_icon_size() == button._ICON_SIZE

        button.setCompact(True)
        assert button._current_icon_size() == button._COMPACT_SIZE // 2
        button.set_status_state("starting")
        assert button._spinner_timer.isActive()
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_top_status_spinner_respects_reduced_motion_but_keeps_static_indicator(qt_app, monkeypatch):
    import ui_.widgets.chrome as chrome_widgets
    from ui import TopStatusButton

    monkeypatch.setattr(chrome_widgets, "system_animations_enabled_for_status", lambda: False)
    button = TopStatusButton(None)
    try:
        button.show()
        qt_app.processEvents()
        button.set_status_state("bootstrapping")

        assert button._status_state in button._SPINNER_STATES
        assert not button._spinner_timer.isActive()
        assert button._current_icon_size() == button._ICON_SIZE

        button.set_status_state("failed")
        assert not button._spinner_timer.isActive()
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()

def test_top_status_spinner_preserves_caption_and_closes_every_paint(qt_app, monkeypatch):
    from PySide6.QtCore import Qt, qInstallMessageHandler
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QStyleOptionButton
    import ui_.widgets.chrome as chrome_widgets
    from ui import TopStatusButton

    monkeypatch.setattr(chrome_widgets, "system_animations_enabled_for_status", lambda: True)
    messages = []

    def capture_qt_message(_mode, _context, message):
        messages.append(str(message))

    previous_handler = qInstallMessageHandler(capture_qt_message)
    button = TopStatusButton(None)
    try:
        button.setText("Bootstrapping")
        button.resize(button.fullWidthHint(), button._HEIGHT)
        button.show()
        qt_app.processEvents()
        button.set_status_state("bootstrapping")

        option = QStyleOptionButton()
        button.initStyleOption(option)
        assert button._display_text(option) == "Bootstrapping"
        spinner_icon = button._make_spinner_icon(
            button._ICON_SIZE, option.palette.buttonText().color()
        )
        assert not spinner_icon.isNull()

        image = QImage(
            button.size(),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        button.render(image)
        qt_app.processEvents()

        button.setCompact(True)
        compact_option = QStyleOptionButton()
        button.initStyleOption(compact_option)
        compact_icon = button._make_spinner_icon(
            button._current_icon_size(),
            compact_option.palette.buttonText().color(),
        )
        assert not compact_icon.isNull()
        button.render(image)
        qt_app.processEvents()
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()
        qInstallMessageHandler(previous_handler)

    painter_warnings = [
        message for message in messages
        if "QBackingStore::endPaint()" in message
        or "active painter" in message
    ]
    assert not painter_warnings

def test_glass_navigation_focus_outline_is_reserved_for_keyboard_navigation():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/widgets/navigation.py").read_text(encoding="utf-8")
    glass = source[
        source.index("class GlassButtonSurface"):
        source.index("class GlassNavigationButton")
    ]

    assert "elif self._keyboard_focus:" in glass
    assert "def _is_keyboard_focus_reason(reason) -> bool:" in glass
    assert "Qt.FocusReason.TabFocusReason" in glass
    assert "Qt.FocusReason.BacktabFocusReason" in glass
    assert "Qt.FocusReason.ShortcutFocusReason" in glass
    assert "elif self.hasFocus():" not in glass
    navigation = source[
        source.index("class GlassNavigationButton"):
        source.index("class UpdatesMenuButton")
    ]
    assert "State_HasFocus" in navigation
    assert "State_KeyboardFocusChange" in navigation
    assert "painter.end()" in navigation

    updates = source[
        source.index("class UpdatesMenuButton"):
        source.index("class HoverIconButton")
    ]
    assert "self._paint_glass_surface()" in updates
    assert "icon.paint(" in updates
    assert "painter.drawText(" in updates
    assert "self._menu_indicator_path()" in updates
    assert "QStyleOptionToolButton" not in updates
    assert "QToolButton.paintEvent(self, event)" not in updates


def test_numeric_spinbox_arrow_subcontrols_do_not_cover_rounded_outer_corners():
    repository = Path(__file__).resolve().parents[1]
    design = (repository / "src/ui_/window/design.py").read_text(encoding="utf-8")
    settings = (repository / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    tor_services = (repository / "src/ui_/window/tor_services_page.py").read_text(encoding="utf-8")
    onion_hosting = (repository / "src/ui_/window/onion_hosting_page.py").read_text(encoding="utf-8")

    for source in (design, settings, tor_services, onion_hosting):
        assert "subcontrol-origin: padding; subcontrol-position: top right;" in source
        assert "subcontrol-origin: padding; subcontrol-position: bottom right;" in source
        assert "margin: 2px 2px 0 0;" in source
        assert "margin: 0 2px 2px 0;" in source
        assert "border-top-right-radius: 4px;" in source
        assert "border-bottom-right-radius: 4px;" in source

    for source in (tor_services, onion_hosting):
        assert "QSpinBox::up-button {{" in source
        assert "QSpinBox::down-button {{" in source

    # No later rectangular field-colored rule is allowed to paint over the
    # right edge of the Settings spinbox after the inset rules have been declared.
    settings_spin_rules = settings[
        settings.index("QAbstractSpinBox::up-button {{"):
        settings.index("QPushButton#settingsActionButton {{")
    ]
    assert "background: {field}; border: none;" not in settings_spin_rules
    assert settings_spin_rules.count("QAbstractSpinBox::up-button {{") == 1
    assert settings_spin_rules.count("QAbstractSpinBox::down-button {{") == 1


def test_notification_island_and_its_buttons_follow_the_active_visual_palette():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    chrome_source = (repository / "src/ui_/widgets/chrome.py").read_text(encoding="utf-8")
    island = chrome_source[
        chrome_source.index("class GlassIsland"):
        chrome_source.index("class _ReleaseSafeButton")
    ]
    shell_start = source.index("def _apply_shell_styles(self, mode=None):")
    shell_end = source.index("def _sync_tray_menu_theme", shell_start)
    shell = source[shell_start:shell_end]

    assert "def set_palette(self, top: str, bottom: str, outline: str)" in island
    assert "colors = (QColor(top), QColor(bottom), QColor(outline))" in island
    assert "self._top_color, self._bottom_color, self._outline_color = colors" in island
    assert "island.set_palette(p.surface, p.header, p.border)" in shell
    assert "tinted(p.surface, 232)" in shell
    assert "tinted(p.header, 224)" in shell
    assert "background: {p.field}; color: {p.muted};" in shell
    assert "background: {notification_surface}; color: {accent};" in shell
    assert "border: none; border-radius: 17px;" in shell
    assert "QWidget#menuBarCorner QPushButton#notificationButton:hover" in shell
    assert "background: {p.selected}; border: none;" in shell
    assert "background: {ready_surface}; color: {p.success};" in shell
    assert "background: {starting_surface}; color: {p.accent};" in shell
    assert "background: {stopping_surface}; color: {p.warning};" in shell
    assert "background: {failed_surface}; color: {exit_red};" in shell
    assert "background: {qss_rgba(exit_red, 44)}; border: none;" in shell
    assert "self.exit_nav_button.setThemeColors(" in shell
    assert 'exit_red = "#D92D20" if not dark else "#F04438"' in shell
    assert "border: none;" in shell

def test_event_log_drawer_width_stays_fixed_when_home_resizes(qt_app):
    from types import SimpleNamespace
    from ui_.window.proxy_window import ProxyWindow

    width = {"value": 1440}
    window = SimpleNamespace(width=lambda: width["value"])

    for resized_width in (1440, 1180, 900, 600):
        width["value"] = resized_width
        assert ProxyWindow._logs_drawer_width(window) == 360


def test_system_animation_preference_uses_cache_without_blocking(monkeypatch):
    import time
    import ui_.window.theme as theme

    platform = "torproxy-test-platform"
    cached_at = time.monotonic()
    monkeypatch.setattr(theme.sys, "platform", platform)
    monkeypatch.setitem(theme._SYSTEM_ANIMATION_CACHE, platform, (True, cached_at))
    monkeypatch.setattr(
        theme,
        "_detect_system_animations_enabled",
        lambda _platform: pytest.fail("A cached motion preference must not trigger a synchronous OS query."),
    )
    monkeypatch.setattr(
        theme,
        "_refresh_system_animations_enabled_async",
        lambda _platform: None,
    )

    assert theme.system_animations_enabled() is True

    # An expired positive cache must fail closed: the desktop preference may
    # have changed to Reduce Motion since the last background refresh.
    monkeypatch.setitem(
        theme._SYSTEM_ANIMATION_CACHE,
        platform,
        (True, cached_at - theme._SYSTEM_ANIMATION_CACHE_TTL_SECONDS - 1),
    )
    refreshes = []
    monkeypatch.setattr(
        theme,
        "_refresh_system_animations_enabled_async",
        lambda selected: refreshes.append(selected),
    )
    assert theme.system_animations_enabled() is False
    assert refreshes == [platform]


def test_theme_motion_preference_is_prefetched_during_window_initialization():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    assert "prefetch_system_animations_enabled()" in source





def test_clear_proxy_callback_releases_external_setting_when_it_no_longer_routes_to_torproxy(monkeypatch):
    import json
    from types import SimpleNamespace
    import ui_.window.proxy_window as proxy_module
    from ui_.window.proxy_window import ProxyWindow

    monkeypatch.setattr(proxy_module, "set_localized_text", lambda *_args: None)
    logs = []
    completions = []
    host = SimpleNamespace(
        _system_proxy_action_busy=True,
        proxy_set=True,
        _system_proxy_is_cleared=False,
        _system_proxy_clear_failed=True,
        proxy_status_label=object(),
        logs_widget=SimpleNamespace(
            update_log=lambda message, **kwargs: logs.append((message, kwargs))
        ),
        _sync_system_proxy_control_state=lambda: None,
        _update_proxy_buttons=lambda: None,
        _complete_proxy_shutdown_after_clear=lambda success, detail: completions.append(
            (success, detail)
        ),
    )
    result = {
        "success": False,
        "reason": "external_change",
        "detail": "Windows proxy settings changed outside TorProxy (ProxyServer).",
        "proxy_still_points_to_torproxy": False,
        "changed_fields": ["ProxyServer"],
    }

    ProxyWindow._on_clear_proxy_finished(host, json.dumps(result))

    assert host._system_proxy_action_busy is False
    assert host.proxy_set is False
    assert host._system_proxy_is_cleared is True
    assert host._system_proxy_clear_failed is False
    assert logs and logs[0][1].get("level") == "warning"
    assert completions == [(True, "")]


def test_clear_proxy_callback_blocks_exit_if_os_may_still_route_to_torproxy(monkeypatch):
    import json
    from types import SimpleNamespace
    import ui_.window.proxy_window as proxy_module
    from ui_.window.proxy_window import ProxyWindow

    monkeypatch.setattr(proxy_module, "set_localized_text", lambda *_args: None)
    errors = []
    host = SimpleNamespace(
        _system_proxy_action_busy=True,
        proxy_set=True,
        _system_proxy_is_cleared=False,
        _system_proxy_clear_failed=False,
        proxy_status_label=object(),
        _sync_system_proxy_control_state=lambda: None,
        _on_clear_proxy_error=lambda detail: errors.append(detail),
    )
    result = {
        "success": False,
        "reason": "external_change",
        "detail": "Windows proxy settings changed outside TorProxy (ProxyServer).",
        "proxy_still_points_to_torproxy": True,
        "changed_fields": ["ProxyServer"],
    }

    ProxyWindow._on_clear_proxy_finished(host, json.dumps(result))

    assert host._system_proxy_action_busy is False
    assert host.proxy_set is True
    assert errors == [result["detail"]]


def test_shutdown_skips_a_second_proxy_clear_while_an_existing_operation_is_busy():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    shutdown = source[
        source.index("    def _stop_services_worker(self)"):
        source.index("    def _start_application_exit_tor_cleanup", source.index("    def _stop_services_worker(self)"))
    ]

    assert "if self.proxy_set and should_restore_proxy and not self._system_proxy_action_busy:" in shutdown
    assert "proxy_restore_result = self._manage_system_proxy_detailed(" in shutdown
    assert "proxy_still_points_to_torproxy" in shutdown
    assert "TorProxy shutdown was paused because the system proxy could not be safely restored" in shutdown



def test_clear_proxy_clicked_is_a_noop_when_torproxy_does_not_own_the_proxy():
    from types import SimpleNamespace
    from ui_.window.proxy_window import ProxyWindow

    updates = []
    host = SimpleNamespace(
        proxy_set=False,
        _update_proxy_mode_status=lambda: updates.append("status"),
    )

    ProxyWindow.clear_proxy_clicked(host)

    assert updates == ["status"]


def test_exit_does_not_clear_external_system_proxy_when_torproxy_has_no_ownership(monkeypatch):
    import json
    from types import SimpleNamespace
    import ui_.window.proxy_window as proxy_module
    from ui_.window.proxy_window import ProxyWindow

    calls = []
    tunnel_manager = SimpleNamespace(
        status=lambda: {"active": False, "verified": True},
        process_state_path=SimpleNamespace(exists=lambda: False),
    )
    host = SimpleNamespace(
        system_tunnel_manager=tunnel_manager,
        proxy_set=False,
        _system_proxy_action_busy=False,
        _system_proxy_route_may_use_local_listener=False,
        _parent=SimpleNamespace(_closing=True),
        proxy=SimpleNamespace(
            port=8888,
            stop=lambda: calls.append("stop-local-proxy"),
        ),
        tor=SimpleNamespace(stop=lambda: calls.append("stop-tor")),
        _manage_system_proxy_detailed=lambda *_args: calls.append("clear-proxy"),
    )
    monkeypatch.setattr(
        proxy_module,
        "CONFIG",
        {"system_proxy_mode": "unchanged"},
    )

    result = json.loads(ProxyWindow._stop_services_worker(host))

    assert "clear-proxy" not in calls
    assert calls == ["stop-local-proxy", "stop-tor"]
    assert result["proxy_restore"] is None






def test_automatic_proxy_is_restored_before_local_listeners_stop(monkeypatch):
    import json
    from types import SimpleNamespace
    import ui_.window.proxy_window as proxy_module
    from ui_.window.proxy_window import ProxyWindow

    events = []
    host = SimpleNamespace(
        _system_proxy_action_busy=False,
        _system_proxy_route_may_use_local_listener=True,
        proxy_set=True,
        system_tunnel_manager=SimpleNamespace(
            status=lambda: {"active": False, "verified": True},
            process_state_path=SimpleNamespace(exists=lambda: False),
        ),
        _parent=SimpleNamespace(_closing=False),
        proxy=SimpleNamespace(
            port=8888,
            stop=lambda: events.append("stop-proxy"),
        ),
        tor=SimpleNamespace(stop=lambda: events.append("stop-tor")),
        _manage_system_proxy_detailed=lambda *_args: (
            events.append("restore-proxy")
            or {
                "success": True,
                "reason": "restored",
                "detail": "restored",
                "proxy_still_points_to_torproxy": False,
            }
        ),
    )
    monkeypatch.setattr(
        proxy_module,
        "CONFIG",
        {"system_proxy_mode": "unchanged", "system_proxy_auto": True},
    )

    result = json.loads(ProxyWindow._stop_services_worker(host))

    assert events == ["restore-proxy", "stop-proxy", "stop-tor"]
    assert result["proxy_restore"]["success"] is True


def test_external_proxy_is_not_restored_or_disabled_even_in_automatic_mode(monkeypatch):
    import json
    from types import SimpleNamespace
    import ui_.window.proxy_window as proxy_module
    from ui_.window.proxy_window import ProxyWindow

    events = []
    host = SimpleNamespace(
        _system_proxy_action_busy=False,
        _system_proxy_route_may_use_local_listener=False,
        proxy_set=False,
        system_tunnel_manager=SimpleNamespace(
            status=lambda: {"active": False, "verified": True},
            process_state_path=SimpleNamespace(exists=lambda: False),
        ),
        _parent=SimpleNamespace(_closing=False),
        proxy=SimpleNamespace(stop=lambda: events.append("stop-proxy")),
        tor=SimpleNamespace(stop=lambda: events.append("stop-tor")),
        _manage_system_proxy_detailed=lambda *_args: events.append("restore-proxy"),
    )
    monkeypatch.setattr(
        proxy_module,
        "CONFIG",
        {"system_proxy_mode": "unchanged", "system_proxy_auto": True},
    )

    result = json.loads(ProxyWindow._stop_services_worker(host))

    assert events == ["stop-proxy", "stop-tor"]
    assert result["proxy_restore"] is None

def test_shutdown_does_not_stop_local_listeners_while_proxy_change_is_in_flight():
    import pytest
    from types import SimpleNamespace
    from ui_.window.proxy_window import ProxyWindow

    stopped = []
    host = SimpleNamespace(
        _system_proxy_action_busy=True,
        system_tunnel_manager=SimpleNamespace(
            status=lambda: {"active": False, "verified": True},
            process_state_path=SimpleNamespace(exists=lambda: False),
        ),
        _parent=SimpleNamespace(_closing=True),
        proxy=SimpleNamespace(stop=lambda: stopped.append("proxy")),
        tor=SimpleNamespace(stop=lambda: stopped.append("tor")),
    )

    with pytest.raises(RuntimeError, match="system-proxy Set/Clear operation is still in progress"):
        ProxyWindow._stop_services_worker(host)

    assert stopped == []



def test_shutdown_keeps_local_listeners_when_unowned_external_route_still_points_to_saved_endpoint():
    import pytest
    from types import SimpleNamespace
    from ui_.window.proxy_window import ProxyWindow

    stopped = []
    host = SimpleNamespace(
        _system_proxy_action_busy=False,
        _system_proxy_route_may_use_local_listener=True,
        proxy_set=False,
        system_tunnel_manager=SimpleNamespace(
            status=lambda: {"active": False, "verified": True},
            process_state_path=SimpleNamespace(exists=lambda: False),
        ),
        _parent=SimpleNamespace(_closing=True),
        proxy=SimpleNamespace(stop=lambda: stopped.append("proxy")),
        tor=SimpleNamespace(stop=lambda: stopped.append("tor")),
    )

    with pytest.raises(RuntimeError, match="at least one active route still points to TorProxy"):
        ProxyWindow._stop_services_worker(host)

    assert stopped == []

def test_startup_sets_proxy_ownership_only_after_live_snapshot_verification():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    startup_worker = source[
        source.index("    def _prepare_core_startup"):
        source.index("    def _on_core_preparation_finished")
    ]
    startup_callback = source[
        source.index("    def _on_core_preparation_finished"):
        source.index("    def _on_core_preparation_failed")
    ]

    assert "from set_proxy import inspect_proxy_ownership" in startup_worker
    assert "proxy_ownership = inspect_proxy_ownership()" in startup_worker
    assert '"proxy_set": bool(proxy_ownership.get("owned", False))' in startup_worker
    assert 'proxy_ownership.get("owned", False)' in startup_callback
    assert "has_proxy_snapshot()" not in startup_worker

def test_system_proxy_auto_hint_stylesheet_uses_the_active_visual_theme_palette():
    from ui_.window.design import desktop_palette
    from ui_.window.proxy_window import (
        _system_proxy_auto_hint_stylesheet,
        _system_proxy_settings_link_stylesheet,
    )

    for mode in ("light", "dark"):
        for visual_theme in ("violet", "lagoon", "ember", "glacier"):
            palette = desktop_palette(mode, visual_theme)
            popup_stylesheet = _system_proxy_auto_hint_stylesheet(palette)
            link_stylesheet = _system_proxy_settings_link_stylesheet(palette)

            assert f"color: {palette.text}; background: transparent; border: none;" in popup_stylesheet
            assert f"color: {palette.accent};" in link_stylesheet
            assert f"color: {palette.text};" in link_stylesheet
            assert "background: transparent; background-color: transparent;" in link_stylesheet
            assert "border: 0px; border-radius: 0px;" in link_stylesheet
            assert "padding: 0px; margin: 0px; min-height: 0px; min-width: 0px;" in link_stylesheet

    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    popup = source[
        source.index("def _show_system_proxy_auto_hint"):
        source.index("def _dismiss_system_proxy_auto_hint_if_unhovered")
    ]
    assert 'palette = desktop_palette(CONFIG.get("mode", "dark"))' in popup
    assert "self._system_proxy_auto_hint_message.setStyleSheet(" in popup
    assert "popup.setStyleSheet(" not in popup
    assert "_system_proxy_settings_link_stylesheet(palette)" in popup
    assert "settings_link.setAutoFillBackground(False)" in popup
    assert "SystemProxyAutoHintPopup(combo.window(), combo)" in popup
    assert "popup.set_palette(palette)" in popup


def test_system_proxy_auto_hint_popup_renders_one_rounded_surface(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QWidget
    from ui_.window.design import desktop_palette
    from ui_.window.proxy_window import SystemProxyAutoHintPopup

    palette = desktop_palette("light", "lagoon")
    parent = QWidget()
    popup = SystemProxyAutoHintPopup(parent, parent)
    try:
        assert popup.parentWidget() is parent
        assert popup.isWindow() is False
        popup.set_palette(palette)
        popup.resize(260, 86)
        image = QImage(
            popup.size(), QImage.Format.Format_ARGB32_Premultiplied
        )
        image.fill(Qt.GlobalColor.transparent)
        popup.render(image)

        # The center must be painted with the active surface, while a corner
        # remains transparent so there is no rectangular backing surface.
        assert image.pixelColor(130, 43) == QColor(palette.surface)
        assert image.pixelColor(0, 0).alpha() == 0
        # A continuous 1px border separates the popup from the background;
        # the same theme token must be visible at the middle of all four sides.
        assert image.pixelColor(130, 0) == QColor(palette.border)
        assert image.pixelColor(259, 43) == QColor(palette.border)
        assert image.pixelColor(130, 85) == QColor(palette.border)
        assert image.pixelColor(0, 43) == QColor(palette.border)
    finally:
        popup.close()
        popup.deleteLater()
        parent.deleteLater()
        qt_app.processEvents()


def test_system_proxy_dropdown_chevron_animates_open_and_closed(qt_app):
    from PySide6.QtCore import Qt
    from ui_.window.proxy_window import SystemProxyModeComboBox

    combo = SystemProxyModeComboBox()
    try:
        combo.resize(180, 34)
        combo.set_indicator_color("#64748b")
        indicator = combo._indicator

        combo.set_popup_open(True)
        assert combo.popup_open is True
        assert indicator.target_angle == 180.0
        assert indicator._animation.duration() == 180

        combo.set_popup_open(False)
        assert combo.popup_open is False
        assert indicator.target_angle == 0.0

        combo.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        assert indicator.x() == 7
        assert indicator.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    finally:
        combo.hidePopup()
        combo.deleteLater()
        qt_app.processEvents()


def test_system_proxy_dropdown_replaces_native_arrow_and_tracks_auto_popup_visibility():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    combo = source[
        source.index("class SystemProxyModeComboBox"):
        source.index("class ConnectionStatusPill")
    ]
    popup = source[
        source.index("class SystemProxyAutoHintPopup"):
        source.index("def _system_proxy_settings_link_stylesheet")
    ]
    home_theme = source[
        source.index("def _apply_home_theme"):
        source.index("def _sync_system_proxy_control_state")
    ]
    toggle = source[
        source.index("def _toggle_system_proxy_auto_hint"):
        source.index("def _hide_system_proxy_auto_hint")
    ]
    hide = source[
        source.index("def _hide_system_proxy_auto_hint"):
        source.index("def _show_system_proxy_auto_hint")
    ]
    hint = source[
        source.index("def _show_system_proxy_auto_hint"):
        source.index("def _dismiss_system_proxy_auto_hint_if_unhovered")
    ]
    dismiss = source[
        source.index("def _dismiss_system_proxy_auto_hint_if_unhovered"):
        source.index("def _open_system_proxy_automatic_settings")
    ]

    assert "self.system_proxy_mode.automatic_mode_requested.connect(" in source
    assert "self._toggle_system_proxy_auto_hint" in source
    assert "QComboBox#systemProxyMode::down-arrow {{ image: none; width: 0; height: 0; }}" in home_theme
    assert "self._indicator.set_expanded(opened)" in combo
    assert "self.set_popup_open(True)" in combo
    assert "self.set_popup_open(False)" in combo
    assert "SystemProxyAutoHintPopup(combo.window(), combo)" in hint
    assert "popup.visibility_changed.connect(combo.set_popup_open)" in hint
    assert "popup.dismiss_requested.connect(self._hide_system_proxy_auto_hint)" in hint
    assert "popup_parent.mapFromGlobal(QPoint(x, y))" in hint
    assert "super().__init__(parent)" in popup
    assert "self._toggle_target = toggle_target" in popup
    assert "Qt.WindowType.Tool" not in popup
    assert "Qt.WidgetAttribute.WA_ShowWithoutActivating" not in popup
    assert "def mousePressEvent(self, event) -> None:" in combo
    assert "def mouseReleaseEvent(self, event) -> None:" in combo
    assert "self.setFocus(Qt.FocusReason.MouseFocusReason)" not in combo
    assert "self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)" in combo
    assert "self.automatic_mode_requested.emit()" in combo
    assert "Auto toggling is handled exactly once on MouseButtonPress." in combo
    assert 'getattr(event, "globalPosition", None)' in popup
    assert "popup_rect.contains(global_pos)" in popup
    assert "toggle_rect.contains(global_pos)" in popup
    assert "self.dismiss_requested.emit()\n                    return True" in popup
    assert "combo_rect.contains(cursor_pos)" in dismiss
    assert "popup_rect.contains(cursor_pos)" in dismiss
    assert "self.visibility_changed.emit(True)" in popup
    assert "self.visibility_changed.emit(False)" in popup
    assert "self._hide_system_proxy_auto_hint()" in toggle
    assert "popup.hide()" in hide
    assert "self._hide_system_proxy_auto_hint()" in hint


def test_system_proxy_auto_popup_toggles_on_combo_click_and_dismisses_outside(
    qt_app, monkeypatch
):
    from types import MethodType, SimpleNamespace

    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget
    import ui_.window.proxy_window as proxy_window

    monkeypatch.setattr(
        proxy_window,
        "CONFIG",
        SimpleNamespace(
            get=lambda key, default=None: {
                "system_proxy_auto": True,
                "mode": "dark",
            }.get(key, default)
        ),
    )

    # Use the real ProxyWindow popup method on a lightweight QWidget host so
    # the test covers the production signal -> popup -> visibility lifecycle.
    host = QWidget()
    layout = QVBoxLayout(host)
    combo = proxy_window.SystemProxyModeComboBox(host)
    outside = QPushButton("Outside", host)
    layout.addWidget(combo)
    layout.addWidget(outside)
    host.system_proxy_mode = combo
    host._parent = None
    host._system_proxy_auto_hint_popup = None
    host._system_proxy_auto_hint_timer = QTimer(host)
    host._system_proxy_auto_hint_timer.setSingleShot(True)
    host._show_system_proxy_auto_hint = MethodType(
        proxy_window.ProxyWindow._show_system_proxy_auto_hint, host
    )
    host._hide_system_proxy_auto_hint = MethodType(
        proxy_window.ProxyWindow._hide_system_proxy_auto_hint, host
    )
    host._toggle_system_proxy_auto_hint = MethodType(
        proxy_window.ProxyWindow._toggle_system_proxy_auto_hint, host
    )
    host._open_system_proxy_automatic_settings = MethodType(
        proxy_window.ProxyWindow._open_system_proxy_automatic_settings, host
    )
    host._dismiss_system_proxy_auto_hint_if_unhovered = MethodType(
        proxy_window.ProxyWindow._dismiss_system_proxy_auto_hint_if_unhovered,
        host,
    )
    host._system_proxy_auto_hint_timer.timeout.connect(
        host._dismiss_system_proxy_auto_hint_if_unhovered
    )
    combo.automatic_mode_requested.connect(host._toggle_system_proxy_auto_hint)

    try:
        host.show()
        qt_app.processEvents()
        outside.setFocus(Qt.FocusReason.OtherFocusReason)
        qt_app.processEvents()
        assert outside.hasFocus()

        QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        popup = host._system_proxy_auto_hint_popup
        assert popup is not None and popup.isVisible()
        assert combo.popup_open is True
        # Clicking the Auto-mode selector must not steal keyboard focus or
        # leave its :focus styling active after the pointer moves elsewhere.
        assert outside.hasFocus()
        assert not combo.hasFocus()

        # While open, a press on the owning ComboBox is consumed by the
        # popup's application event filter and closes it immediately. Releasing
        # inside the ComboBox must not reopen it.
        QTest.mousePress(
            combo, Qt.MouseButton.LeftButton, pos=combo.rect().center()
        )
        qt_app.processEvents()
        assert not popup.isVisible()
        assert combo.popup_open is False
        assert not host._system_proxy_auto_hint_timer.isActive()
        QTest.mouseRelease(
            combo, Qt.MouseButton.LeftButton, pos=combo.rect().center()
        )
        qt_app.processEvents()
        assert not popup.isVisible()

        # The result must be identical when the pointer is released outside
        # the ComboBox after pressing it: release position is not the toggle.
        QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert popup.isVisible()
        QTest.mousePress(
            combo, Qt.MouseButton.LeftButton, pos=combo.rect().center()
        )
        qt_app.processEvents()
        assert not popup.isVisible()
        QTest.mouseRelease(
            combo,
            Qt.MouseButton.LeftButton,
            pos=QPoint(combo.width() + 8, combo.height() // 2),
        )
        qt_app.processEvents()
        assert not popup.isVisible()

        QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert popup.isVisible()

        # The auto-dismiss timer must not close the hint while the pointer is
        # still over the ComboBox that opened it.
        combo_center = combo.mapToGlobal(combo.rect().center())
        monkeypatch.setattr(
            proxy_window,
            "QCursor",
            SimpleNamespace(pos=lambda: combo_center),
        )
        host._dismiss_system_proxy_auto_hint_if_unhovered()
        assert popup.isVisible()

        # Click in the host's unused top-left margin, guaranteed to be
        # outside both the ComboBox and the popup overlay.
        QTest.mouseClick(host, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
        qt_app.processEvents()
        assert not popup.isVisible()
        assert combo.popup_open is False

        # Reopen through the System Proxy control before testing clicks in the
        # overlay itself; hidden popups naturally receive no pointer events.
        QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert popup.isVisible()

        # Clicking the popup surface or its informational label must not
        # dismiss it; the pointer is inside the popup's visible global rect.
        QTest.mouseClick(
            popup,
            Qt.MouseButton.LeftButton,
            pos=QPoint(popup.width() - 6, popup.height() - 6),
        )
        qt_app.processEvents()
        assert popup.isVisible()
        message = host._system_proxy_auto_hint_message
        QTest.mouseClick(message, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert popup.isVisible()

        # The Settings link has its own action and closes the popup normally.
        link = host._system_proxy_auto_hint_link
        QTest.mouseClick(link, Qt.MouseButton.LeftButton)
        qt_app.processEvents()
        assert not popup.isVisible()
        assert combo.popup_open is False
    finally:
        host._system_proxy_auto_hint_timer.stop()
        if host._system_proxy_auto_hint_popup is not None:
            host._system_proxy_auto_hint_popup.hide()
        host.close()
        host.deleteLater()
        qt_app.processEvents()



def test_titlebar_activity_label_elides_long_text_and_restores_full_text(qt_app):
    from PySide6.QtCore import Qt
    from ui_.window.custom_titlebar import _ActivityTitleLabel

    label = _ActivityTitleLabel()
    label.resize(76, 24)
    full_text = "Loading Keyboard Shortcuts…"
    label.set_full_text(full_text)
    qt_app.processEvents()

    assert label.isVisible()
    assert label.text() != full_text
    assert label.toolTip() == full_text
    assert label.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    label.resize(520, 24)
    qt_app.processEvents()
    assert label.text() == full_text
    assert label.toolTip() == ""

    label.set_full_text("")
    assert label.isHidden()
    label.deleteLater()


def test_titlebar_activity_is_driven_by_real_startup_and_lazy_page_phases():
    repository = Path(__file__).resolve().parents[1]
    titlebar = (repository / "src/ui_/window/custom_titlebar.py").read_text(encoding="utf-8")
    ui = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    activity_source = (repository / "src/ui_/window/mixins/deferred_pages.py").read_text(encoding="utf-8")
    proxy = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    i18n = (repository / "src/ui_/window/i18n.py").read_text(encoding="utf-8")

    assert 'self.activity_label = _ActivityTitleLabel(self)' in titlebar
    assert 'layout.addWidget(self.activity_label' in titlebar
    assert 'def set_activity_text(self, text: str)' in titlebar
    assert 'QLabel#windowTitleActivity' in ui
    assert 'def set_activity_status(self, key: str, message: str' in activity_source
    assert 'def clear_activity_status(self, key: str)' in activity_source
    assert 'self.title_bar.set_activity_text(rendered)' in ui
    assert 'f"Loading {self._page_titles.get(index, \'page\')}…"' in activity_source
    assert 'self._set_titlebar_activity("startup.core", stage, 55)' in proxy
    assert '"startup.runtime", "Loading Tor and proxy components…", 40' in proxy
    assert '"Loading Tor and proxy components…":' in i18n
    assert '"Preparing connection services…":' in i18n



def test_main_navigation_label_geometry_stays_inside_button_content(qt_app):
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QFontMetrics, QIcon, QPixmap
    from ui_.widgets.navigation import GlassNavigationButton, UpdatesMenuButton

    pixmap = QPixmap(17, 17)
    pixmap.fill(Qt.GlobalColor.white)
    icon = QIcon(pixmap)

    navigation = GlassNavigationButton("Developer Tor")
    navigation.setObjectName("topNavButton")
    navigation.setCheckable(True)
    navigation.setIcon(icon)
    navigation.setIconSize(QSize(17, 17))
    navigation.setStyleSheet(
        "QPushButton#topNavButton { padding: 0 8px; font-size: 9pt; font-weight: 600; }"
        "QPushButton#topNavButton:checked { font-weight: 700; }"
    )
    navigation.resize(100, 32)

    updates = UpdatesMenuButton()
    updates.setObjectName("updatesNavButton")
    updates.setText("Updates")
    updates.setCheckable(True)
    updates.setIcon(icon)
    updates.setIconSize(QSize(17, 17))
    updates.setStyleSheet(
        "QToolButton#updatesNavButton { padding-left: 16px; padding-right: 30px; "
        "font-size: 9pt; font-weight: 600; }"
        "QToolButton#updatesNavButton:checked { font-weight: 700; }"
    )
    updates.resize(120, 32)

    try:
        for button in (navigation, updates):
            button.ensurePolished()
            for selected in (False, True):
                button.setChecked(selected)
                qt_app.processEvents()
                label_area, icon_rect, text_rect, shown_text = button._label_geometry()

                assert label_area.contains(icon_rect)
                assert label_area.contains(text_rect)
                assert QFontMetrics(button._label_font()).horizontalAdvance(
                    shown_text
                ) <= text_rect.width()
    finally:
        navigation.deleteLater()
        updates.deleteLater()



def test_navigation_buttons_do_not_resize_on_hover_but_selected_page_stays_expanded(qt_app):
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QIcon, QPixmap
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget
    from ui_.widgets.navigation import GlassNavigationButton, UpdatesMenuButton

    pixmap = QPixmap(17, 17)
    pixmap.fill(Qt.GlobalColor.white)
    icon = QIcon(pixmap)
    parent = QWidget()

    navigation = GlassNavigationButton("Developer Tor", parent)
    navigation.setObjectName("topNavButton")
    navigation.setIcon(icon)
    navigation.setIconSize(QSize(17, 17))
    navigation.setCheckable(True)
    navigation.setStyleSheet(
        "QPushButton#topNavButton { padding: 0 8px; font-size: 9pt; font-weight: 600; }"
        "QPushButton#topNavButton:checked { font-weight: 700; }"
    )
    navigation.setGeometry(10, 12, 150, 32)

    updates = UpdatesMenuButton(parent)
    updates.setObjectName("updatesNavButton")
    updates.setText("Updates")
    updates.setIcon(icon)
    updates.setIconSize(QSize(17, 17))
    updates.setCheckable(True)
    updates.setStyleSheet(
        "QToolButton#updatesNavButton { padding-left: 16px; padding-right: 30px; "
        "font-size: 9pt; font-weight: 600; }"
        "QToolButton#updatesNavButton:checked { font-weight: 700; }"
    )
    updates.setGeometry(200, 12, 130, 32)

    try:
        parent.resize(420, 60)
        parent.show()
        qt_app.processEvents()
        QTest.mouseMove(parent, parent.rect().bottomRight())
        qt_app.processEvents()

        for button in (navigation, updates):
            button.setChecked(False)
            QTest.qWait(350)
            qt_app.processEvents()
            compact_hint = button.sizeHint().width()
            button.resize(max(45, compact_hint - 28), button.height())
            qt_app.processEvents()
            compact_geometry = button.size()
            assert button._label_geometry()[3] != button.text()

            # Hover must not change size hints, geometry, or the compact caption.
            QTest.mouseMove(button, button.rect().center())
            qt_app.processEvents()
            assert not button._hover_expanded
            assert button.sizeHint().width() == compact_hint
            assert button.size() == compact_geometry
            assert button._label_geometry()[3] != button.text()

            QTest.mouseMove(parent, parent.rect().bottomRight())
            qt_app.processEvents()
            assert not button._hover_expanded
            assert button.sizeHint().width() == compact_hint

            # Selecting the page expands it once; hovering the already-expanded
            # active item must not add another pixel or trigger a layout change.
            button.setChecked(True)
            QTest.qWait(350)
            qt_app.processEvents()
            selected_hint = button.sizeHint().width()
            assert button._hover_expanded
            assert selected_hint >= button._required_hover_width()
            button.resize(selected_hint, button.height())
            qt_app.processEvents()
            assert button._label_geometry()[3] == button.text()

            QTest.mouseMove(button, button.rect().center())
            qt_app.processEvents()
            assert button._hover_expanded
            assert button.sizeHint().width() == selected_hint
            assert button._label_geometry()[3] == button.text()

            QTest.mouseMove(parent, parent.rect().bottomRight())
            qt_app.processEvents()
            assert button._hover_expanded
            assert button.sizeHint().width() == selected_hint
    finally:
        parent.close()
        parent.deleteLater()
        qt_app.processEvents()


def test_navigation_selection_width_is_eased_and_retargets_without_jumping(
    qt_app, monkeypatch,
):
    from PySide6.QtCore import QAbstractAnimation, QEasingCurve
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QWidget
    from ui_.widgets.navigation import GlassNavigationButton
    import ui_.widgets.navigation as navigation_module

    monkeypatch.setattr(
        navigation_module, "system_animations_enabled", lambda: True
    )

    class LongExpandedButton(GlassNavigationButton):
        def _required_hover_width(self):
            return 150

    parent = QWidget()
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    first = LongExpandedButton("Home", parent)
    second = LongExpandedButton("Developer Tor", parent)
    for button in (first, second):
        button.setCheckable(True)
        button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        layout.addWidget(button)

    try:
        parent.resize(420, 50)
        parent.show()
        qt_app.processEvents()

        first_start_width = first.width()
        second_start_x = second.x()
        first_target_width = first.navigation_expanded_width()
        assert first_target_width > first_start_width

        first.setChecked(True)
        assert first._navigation_width_animation.duration() == 300
        assert (
            first._navigation_width_animation.easingCurve().type()
            == QEasingCurve.Type.InOutCubic
        )
        assert (
            first._navigation_width_animation.state()
            == QAbstractAnimation.State.Running
        )

        QTest.qWait(75)
        qt_app.processEvents()
        intermediate_width = first.sizeHint().width()
        intermediate_second_x = second.x()
        assert first_start_width < intermediate_width < first_target_width
        assert second_start_x < intermediate_second_x

        # Retarget while the first transition is still in flight. Both buttons
        # must continue from their currently displayed widths rather than snap.
        first_current_width = first._animated_width
        first.setChecked(False)
        second.setChecked(True)
        assert first._animated_width == first_current_width
        assert (
            first._navigation_width_animation.state()
            == QAbstractAnimation.State.Running
        )
        assert (
            second._navigation_width_animation.state()
            == QAbstractAnimation.State.Running
        )

        QTest.qWait(380)
        qt_app.processEvents()
        assert first._animated_width is None
        assert second._animated_width is None
        assert not first._hover_expanded
        assert second._hover_expanded
        assert second.sizeHint().width() >= second.navigation_expanded_width()
    finally:
        parent.close()
        parent.deleteLater()
        qt_app.processEvents()


def test_connect_button_pauses_animation_drivers_during_live_resize(qt_app):
    from PySide6.QtCore import QAbstractAnimation
    from ui_.btn.pulse_button import PulseButton

    button = PulseButton()
    try:
        button._animations_enabled = True
        button._motion = "ripple"
        button.show()
        qt_app.processEvents()
        button._sync_animations()
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        assert button.halo_anim.state() == QAbstractAnimation.State.Running

        button.set_live_resize_active(True)
        assert button.outer_anim.state() == QAbstractAnimation.State.Paused
        assert button.halo_anim.state() == QAbstractAnimation.State.Paused
        assert not hasattr(button, "_live_resize_refresh_timer")

        button.set_live_resize_active(False)
        assert button.outer_anim.state() == QAbstractAnimation.State.Running
        assert button.halo_anim.state() == QAbstractAnimation.State.Running
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_updates_menu_icon_is_painted_from_normal_qta_artwork(qt_app):
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
    from ui_.widgets.navigation import UpdatesMenuButton

    source = QPixmap(17, 17)
    source.fill(QColor("#ff0000"))
    icon = QIcon(source)

    button = UpdatesMenuButton()
    button.setText("Updates")
    button.setIcon(icon)
    button.setIconSize(QSize(17, 17))
    button.resize(140, 32)
    button.setStyleSheet(
        "QToolButton#updatesNavButton { padding-left: 16px; padding-right: 30px; "
        "font-size: 9pt; font-weight: 600; }"
    )
    button.ensurePolished()
    button.show()
    qt_app.processEvents()

    rendered = QPixmap(button.size())
    rendered.fill(Qt.GlobalColor.transparent)
    painter = QPainter(rendered)
    button.render(painter)
    painter.end()

    _label_area, icon_rect, _text_rect, _shown_text = button._label_geometry()
    icon_pixel = rendered.toImage().pixelColor(icon_rect.center())
    assert icon_pixel.red() > 200
    assert icon_pixel.green() < 80
    assert icon_pixel.blue() < 80

    button.close()
    button.deleteLater()
    qt_app.processEvents()



def test_updates_dropdown_chevron_is_visible_outside_label_clip_and_flips(qt_app):
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtWidgets import QMenu
    from ui_.widgets.navigation import UpdatesMenuButton

    button = UpdatesMenuButton()
    menu = QMenu(button)
    button.setMenu(menu)
    button.setText("Updates")
    button.setMenuIndicatorColor("#ff0000")
    button.setIconSize(QSize(17, 17))
    button.resize(160, 32)
    button.ensurePolished()
    button.show()
    qt_app.processEvents()

    def render_indicator(opened):
        button.setMenuIndicatorOpen(opened)
        image = QPixmap(button.size())
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        button.render(painter)
        painter.end()
        return image.toImage()

    try:
        label_area, _icon_rect, _text_rect, _shown_text = button._label_geometry()
        center_x = button.rect().right() - 13
        center_y = button.rect().bottom() - 8
        down_image = render_indicator(False)
        up_image = render_indicator(True)

        def is_indicator_pixel(image, x, y):
            pixel = image.pixelColor(x, y)
            return pixel.red() > 170 and pixel.green() < 90 and pixel.blue() < 90

        # The arrow must render in its own reserved lane, not be clipped with
        # the label and cloud icon.
        assert center_x > label_area.right()
        assert is_indicator_pixel(down_image, center_x, center_y + 2)
        assert is_indicator_pixel(up_image, center_x, center_y - 2)
        assert not is_indicator_pixel(down_image, center_x, center_y - 2)
        assert not is_indicator_pixel(up_image, center_x, center_y + 2)
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_top_menu_width_ignores_hover_and_expands_only_selected_page(qt_app):
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget
    from ui_.widgets.chrome import TopMenuBar, TopNotificationButton

    class NavigationButton(QPushButton):
        def __init__(self, base_width, expanded_width, checked=False, parent=None):
            super().__init__("", parent)
            self._base_width = base_width
            self._expanded_width = expanded_width
            self.setCheckable(True)
            self.setChecked(checked)
            self.setFixedHeight(32)

        def sizeHint(self):
            return QSize(self._base_width, 32)

        def minimumSizeHint(self):
            return QSize(self._base_width, 32)

        def navigation_compact_width(self):
            return self._base_width

        def navigation_expanded_width(self):
            return self._expanded_width

    class ResponsiveButton(QPushButton):
        def __init__(self, width, parent=None):
            super().__init__(parent)
            self._full_width = width
            self.setFixedSize(width, 34)

        def fullWidthHint(self):
            return self._full_width

        def setCompact(self, compact):
            self.setFixedSize(34 if compact else self._full_width, 34)
            self.updateGeometry()

    menu = TopMenuBar()
    selected = NavigationButton(90, 90, checked=True, parent=menu.navigation)
    inactive = NavigationButton(72, 112, checked=False, parent=menu.navigation)
    menu.navigation_layout.addWidget(selected)
    menu.navigation_layout.addWidget(inactive)

    corner = QWidget(menu)
    corner_layout = QHBoxLayout(corner)
    status = ResponsiveButton(100, corner)
    notifications = TopNotificationButton(corner)
    theme = ResponsiveButton(34, corner)
    exit_button = ResponsiveButton(76, corner)
    corner_layout.addWidget(status)
    corner_layout.addWidget(notifications)
    corner_layout.addWidget(theme)
    corner_layout.addWidget(exit_button)
    menu.set_corner(
        corner,
        exit_button=exit_button,
        status_button=status,
        notification_button=notifications,
    )

    try:
        assert menu._navigation_content_width() == 90 + 72
        assert menu._navigation_content_width() < (
            selected.navigation_expanded_width()
            + inactive.navigation_expanded_width()
        )

        # Fitting the notification-only compact stage must not force status
        # or Exit to compact merely because an inactive item could expand.
        available = (
            menu._required_content_width(1) + menu._COMPACT_EARLY_MARGIN
        )
        margins = menu._row.contentsMargins()
        menu.resize(available + margins.left() + margins.right(), 48)
        menu.show()
        qt_app.processEvents()
        menu._apply_responsive_layout()

        assert menu._compact_stage == 1
        assert notifications.width() == 34
        assert status.width() == status.fullWidthHint()
        assert exit_button.width() == exit_button.fullWidthHint()
    finally:
        menu.close()
        menu.deleteLater()
        qt_app.processEvents()


def test_notifications_compact_before_navigation_captions_can_be_squeezed(qt_app):
    from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget
    from ui_.widgets.chrome import TopMenuBar, TopNotificationButton

    class ResponsiveButton(QPushButton):
        def __init__(self, caption, width, parent=None):
            super().__init__(caption, parent)
            self._full_width = width
            self.setFixedSize(width, 34)

        def fullWidthHint(self):
            return self._full_width

        def setCompact(self, compact):
            self.setFixedSize(34 if compact else self._full_width, 34)
            self.updateGeometry()

    menu = TopMenuBar()
    navigation = QPushButton("Home", menu.navigation)
    navigation.setFixedSize(132, 32)
    menu.navigation_layout.addWidget(navigation)

    corner = QWidget(menu)
    corner_layout = QHBoxLayout(corner)
    status = ResponsiveButton("Ready", 90, corner)
    notifications = TopNotificationButton(corner)
    theme = ResponsiveButton("Theme", 34, corner)
    exit_button = ResponsiveButton("Exit", 74, corner)
    corner_layout.addWidget(status)
    corner_layout.addWidget(notifications)
    corner_layout.addWidget(theme)
    corner_layout.addWidget(exit_button)
    menu.set_corner(
        corner,
        exit_button=exit_button,
        status_button=status,
        notification_button=notifications,
    )

    try:
        # Even with enough width for all full navigation captions, the
        # notification count is surrendered early to preserve that width.
        full_required = menu._required_content_width(0)
        margins = menu._row.contentsMargins()
        available = (
            full_required + menu._COMPACT_EARLY_MARGIN - 1
        )
        menu.resize(available + margins.left() + margins.right(), 48)
        menu.show()
        qt_app.processEvents()
        menu._apply_responsive_layout()

        assert available >= full_required
        assert menu._compact_stage == 1
        assert notifications.width() == 34
        assert status.width() == status.fullWidthHint()
        assert exit_button.width() == exit_button.fullWidthHint()
        assert navigation.width() >= 132
        assert navigation.text() == "Home"
    finally:
        menu.close()
        menu.deleteLater()
        qt_app.processEvents()


def test_top_menu_reflows_on_parent_resize_without_hover(qt_app):
    from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget
    from ui_.widgets.chrome import TopMenuBar

    class ResponsiveButton(QPushButton):
        def __init__(self, width, parent=None):
            super().__init__(parent)
            self._full_width = width
            self.setFixedSize(width, 34)

        def fullWidthHint(self):
            return self._full_width

        def setCompact(self, compact):
            self.setFixedSize(34 if compact else self._full_width, 34)
            self.updateGeometry()

    root = QWidget()
    root_layout = QVBoxLayout(root)
    root_layout.setContentsMargins(0, 0, 0, 0)
    menu = TopMenuBar(root)
    root_layout.addWidget(menu)
    nav_spacer = QWidget(menu.navigation)
    nav_spacer.setFixedSize(280, 32)
    menu.navigation_layout.addWidget(nav_spacer)

    corner = QWidget(menu)
    corner_layout = QHBoxLayout(corner)
    status = ResponsiveButton(100, corner)
    exit_button = ResponsiveButton(76, corner)
    notifications = ResponsiveButton(62, corner)
    theme = ResponsiveButton(34, corner)
    corner_layout.addWidget(status)
    corner_layout.addWidget(exit_button)
    corner_layout.addWidget(notifications)
    corner_layout.addWidget(theme)
    menu.set_corner(
        corner,
        exit_button=exit_button,
        status_button=status,
        notification_button=notifications,
    )

    try:
        root.resize(900, 70)
        root.show()
        qt_app.processEvents()
        assert menu._compact_stage == 0

        # Parent/central-widget resize must update the right island without
        # relying on a mouse hover or any child-button geometry change.
        root.resize(580, 70)
        qt_app.processEvents()
        assert menu.width() == 580
        assert menu._compact_stage == 2
        assert status.width() == status.fullWidthHint()
        assert notifications.width() == 34
        assert exit_button.width() == 34

        root.resize(900, 70)
        qt_app.processEvents()
        assert menu.width() == 900
        assert menu._compact_stage == 0
        assert status.width() == status.fullWidthHint()
        assert exit_button.width() == exit_button.fullWidthHint()
        assert notifications.width() == notifications.fullWidthHint()
    finally:
        root.close()
        root.deleteLater()
        qt_app.processEvents()


def test_native_resize_defers_window_frame_refresh_until_interaction_finishes():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "ui.py").read_text(encoding="utf-8")

    class_start = source.index("class Window")
    resize_start = source.index("    def resizeEvent(self, event):", class_start)
    move_start = source.index("    def moveEvent(self, event):", resize_start)
    next_method = source.find("\n    def ", move_start + 5)
    resize_method = source[resize_start:move_start]
    move_method = source[move_start:next_method]
    exit_start = source.index("            if native_message.message == _WM_EXITSIZEMOVE:")
    exit_end = source.index(
        "            if native_message.message == _WM_MOVING:", exit_start
    )
    exit_handler = source[exit_start:exit_end]

    # Resizing from a top/left edge also produces Qt move notifications.
    # Neither the move-only clamp nor frame refresh should compete with sizing.
    assert "and not self._native_move_loop_active" in resize_method
    assert "and not self._native_size_loop_active" in resize_method
    assert "if IS_WINDOWS:" in move_method
    assert "self._schedule_window_frame_border_refresh()" in resize_method

    # On Windows, MoveEvent must never write a new top-level position. That
    # clamp belongs to WM_MOVING; otherwise a left resize can recursively fight
    # the RECT being updated by WM_SIZING.
    windows_move_guard = move_method.index("if IS_WINDOWS:")
    windows_move_return = move_method.index("return", windows_move_guard)
    non_windows_branch = move_method.index(
        'if hasattr(self, "window_frame_overlay")', windows_move_return
    )
    screen_query = move_method.index("self._screen_for_geometry")
    recursive_move = move_method.index("self.move(target_x, target_y)")
    assert windows_move_guard < windows_move_return < non_windows_branch
    assert non_windows_branch < screen_query < recursive_move

    # WM_ENTERSIZEMOVE cancels stale work; WM_SIZING is a per-edge fallback
    # that activates the same deferral before any resize geometry is applied.
    assert "frame_refresh_timer.stop()" in source[
        source.index("if native_message.message == _WM_ENTERSIZEMOVE:"):
        source.index("if native_message.message == _WM_SIZING:")
    ]
    assert "if native_message.message == _WM_SIZING:" in source
    assert "self._native_size_loop_active = False" in source
    assert "_WM_SIZING = 0x0214" in (
        repository / "src/ui_/window/native_geometry.py"
    ).read_text(encoding="utf-8")
    sizing_start = source.index("if native_message.message == _WM_SIZING:")
    sizing_end = source.index(
        "if native_message.message == _WM_EXITSIZEMOVE:", sizing_start
    )
    sizing_handler = source[sizing_start:sizing_end]
    assert "self._native_move_loop_active = True" in sizing_handler
    assert "self._native_size_loop_active = True" in sizing_handler
    assert "menu_bar.set_live_resize_active(True)" in sizing_handler
    assert "proxy_page.set_live_resize_active(True)" in sizing_handler

    # The native loop owns the final state transition and performs one refresh.
    assert "self._window_frame_refresh_timer" in exit_handler
    assert "frame_refresh_timer.stop()" in exit_handler
    assert "self._apply_window_frame_border(force_native=True)" in exit_handler
    assert "self._native_size_loop_active = False" in exit_handler

    press_start = source.index(
        "if (\n                native_message.message == _WM_NCLBUTTONDOWN"
    )
    press_end = source.index(
        "if native_message.message == _WM_DPICHANGED:", press_start
    )
    press_handler = source[press_start:press_end]
    assert "self._native_size_loop_active = True" in press_handler
    assert "_HTTOPLEFT" in press_handler and "_HTBOTTOMLEFT" in press_handler

    moving_start = source.index("if native_message.message == _WM_MOVING:")
    moving_end = source.index(
        "if native_message.message == _WM_NCCALCSIZE:", moving_start
    )
    moving_handler = source[moving_start:moving_end]
    assert moving_handler.index("if self._native_size_loop_active") < (
        moving_handler.index("user32 = self._native_user32")
    )
    assert "if self._native_size_loop_active:" in moving_handler
    assert "return True, 0" in moving_handler


def test_native_resize_hit_test_identifies_all_four_corners(qt_app):
    from PySide6.QtCore import QPoint, QRect
    from ui import (
        _HTBOTTOMLEFT,
        _HTBOTTOMRIGHT,
        _HTTOPLEFT,
        _HTTOPRIGHT,
        _native_resize_hit_test,
    )

    bounds = QRect(100, 100, 800, 600)
    border = 10
    cases = (
        (QPoint(101, 101), _HTTOPLEFT),
        (QPoint(898, 101), _HTTOPRIGHT),
        (QPoint(101, 698), _HTBOTTOMLEFT),
        (QPoint(898, 698), _HTBOTTOMRIGHT),
    )
    for point, expected in cases:
        assert _native_resize_hit_test(point, bounds, border=border) == expected




def test_top_status_spinner_retries_when_motion_preference_becomes_available(qt_app, monkeypatch):
    import ui_.widgets.chrome as chrome_widgets
    from ui import TopStatusButton

    preference = [False]
    monkeypatch.setattr(
        chrome_widgets,
        "system_animations_enabled_for_status",
        lambda: preference[0],
    )
    button = TopStatusButton(None)
    try:
        button.show()
        qt_app.processEvents()

        button.set_status_state("bootstrapping")
        assert not button._spinner_timer.isActive()

        # The lifecycle state has not changed; only the asynchronously loaded
        # desktop motion preference has become available.
        preference[0] = True
        button.set_status_state("bootstrapping")
        assert button._spinner_timer.isActive()
    finally:
        button.close()
        button.deleteLater()
        qt_app.processEvents()


def test_bootstrap_runtime_text_cannot_be_replaced_by_stale_persian_source():
    repository = Path(__file__).resolve().parents[1]
    proxy_source = (repository / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    i18n_source = (repository / "src/ui_/window/i18n.py").read_text(encoding="utf-8")

    refresh_start = proxy_source.index("    def _refresh_bootstrap_text(self) -> None:")
    refresh_end = proxy_source.index("    def dataValueChanged(self, v):", refresh_start)
    refresh_method = proxy_source[refresh_start:refresh_end]
    paint_start = i18n_source.index('elif event_type == QEvent.Type.Paint and self._language == "fa":')
    paint_end = i18n_source.index("# Other text-bearing widgets may receive runtime text after being", paint_start)
    paint_filter = i18n_source[paint_start:paint_end]

    assert 'setattr(label, "_torproxy_i18n_source_text", full_text)' in refresh_method
    assert 'setattr(label, "_torproxy_i18n_rendered_text", rendered)' in refresh_method
    assert 'watched.objectName() == "bootstrapDetail"' in paint_filter

def test_host_policy_tunnel_restart_validates_tor_endpoint(tmp_path):
    from ui_.window.host_policy_support import HostPolicyTunnelApplier

    tor_binary = tmp_path / "tor"
    tor_binary.write_bytes(b"test executable")

    valid = SimpleNamespace(
        socks_port="9050",
        tor_path=str(tor_binary),
        lyrebird_path=str(tmp_path / "missing-lyrebird"),
    )
    assert HostPolicyTunnelApplier._resolve_tor_start_args(valid) == (
        9050,
        [str(tor_binary)],
    )

    invalid_port = SimpleNamespace(
        socks_port="not-a-port",
        tor_path=str(tor_binary),
        lyrebird_path="",
    )
    assert HostPolicyTunnelApplier._resolve_tor_start_args(invalid_port) is None

    out_of_range_port = SimpleNamespace(
        socks_port="70000",
        tor_path=str(tor_binary),
        lyrebird_path="",
    )
    assert HostPolicyTunnelApplier._resolve_tor_start_args(out_of_range_port) is None

    missing_tor = SimpleNamespace(
        socks_port=9050,
        tor_path=str(tmp_path / "missing-tor"),
        lyrebird_path=str(tor_binary),
    )
    assert HostPolicyTunnelApplier._resolve_tor_start_args(missing_tor) is None



def test_notification_menu_is_a_single_rounded_popup_and_toggles_on_button_click(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton
    from ui import Window
    from ui_.widgets.chrome import TopNotificationButton
    from ui_.widgets.overlays import RoundedPopupMenu

    button = TopNotificationButton()
    menu = RoundedPopupMenu(button)
    menu.addAction("Notification test")
    owner = SimpleNamespace(
        notification_btn=button,
        notifications_menu=menu,
    )
    menu.aboutToShow.connect(lambda: button.setChecked(True))
    menu.aboutToHide.connect(lambda: button.setChecked(False))
    button.clicked.connect(lambda: Window._show_notifications(owner))

    assert isinstance(button, QPushButton)
    assert menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert menu.testAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
    assert menu.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert menu.windowFlags() & Qt.WindowType.NoDropShadowWindowHint

    button.show()
    qt_app.processEvents()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center())
    QTest.qWait(40)
    assert menu.isVisible()
    assert button.isChecked()

    # The same button click hides an open menu instead of opening it again.
    QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center())
    QTest.qWait(40)
    assert not menu.isVisible()
    assert not button.isChecked()

    button.close()
    button.deleteLater()
    menu.deleteLater()
    qt_app.processEvents()
