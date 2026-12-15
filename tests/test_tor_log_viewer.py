from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from torproxy.tor_manager import TorManager, TorSettings
from torproxy.log_reader import read_log_anchor, read_log_page_before, read_log_tail, read_log_update


def test_bootstrap_log_parser_understands_control_port_and_notice_formats():
    assert TorManager._parse_bootstrap_log_line(
        '[notice] Bootstrapped 0% (starting): Starting'
    ) == (0, "Starting")
    assert TorManager._parse_bootstrap_log_line(
        'NOTICE BOOTSTRAP PROGRESS=12 TAG=conn_done SUMMARY="Connected to a relay"'
    ) == (12, "Connected to a relay")
    assert TorManager._parse_bootstrap_log_line(
        '[notice] Bootstrapped 100% (done): Done'
    ) == (100, "Done")
    assert TorManager._parse_bootstrap_log_line("[warn] Bridge connection failed") is None


def test_bootstrap_log_updates_read_only_new_appended_lines(tmp_path):
    manager = TorManager(TorSettings(executable=tmp_path / "tor", data_directory=tmp_path / "data"))
    manager.log_path = tmp_path / "logs" / "tor.log"
    manager.log_path.parent.mkdir()
    manager.log_path.write_text(
        '[notice] Bootstrapped 0% (starting): Starting\n',
        encoding="utf-8",
    )
    manager._bootstrap_log_offset = 0

    assert manager._read_bootstrap_log_updates() == [(0, "Starting")]
    assert manager._read_bootstrap_log_updates() == []

    with manager.log_path.open("a", encoding="utf-8") as handle:
        handle.write('[notice] Bootstrapped 10% (conn_done): Connected to a relay\n')
    assert manager._read_bootstrap_log_updates() == [(10, "Connected to a relay")]


def test_live_log_clear_truncates_file_and_keeps_active_handle_writable(tmp_path):
    manager = TorManager(TorSettings(executable=tmp_path / "tor", data_directory=tmp_path / "data"))
    manager.log_path = tmp_path / "logs" / "tor.log"
    manager.log_path.parent.mkdir()
    handle = manager.log_path.open("ab", buffering=0)
    manager._log_handle = handle
    handle.write(b"old notice line\n")
    try:
        manager.clear_log_file()
        assert manager.log_path.read_bytes() == b""
        handle.write(b"new notice line\n")
        assert manager.log_path.read_bytes() == b"new notice line\n"
    finally:
        handle.close()
        manager._log_handle = None


def test_tail_and_older_pages_have_no_gaps_or_duplicates(tmp_path):
    path = tmp_path / "tor.log"
    rows = [f"line-{index:03d}" for index in range(20)]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    tail, cursor, size = read_log_tail(path, 5)
    assert [text for _offset, text in tail] == rows[-5:]
    assert size == path.stat().st_size

    older, older_cursor = read_log_page_before(path, cursor, 5)
    assert [text for _offset, text in older] == rows[-10:-5]
    assert older_cursor == older[0][0]

    oldest, oldest_cursor = read_log_page_before(path, older_cursor, 5)
    assert [text for _offset, text in oldest] == rows[-15:-10]
    assert oldest_cursor == oldest[0][0]


def test_log_tail_and_pagination_are_bounded(tmp_path):
    path = tmp_path / "tor.log"
    path.write_text("".join(f"entry-{index}\n" for index in range(5000)), encoding="utf-8")
    tail, cursor, _size = read_log_tail(path, 100)
    assert len(tail) == 100
    assert tail[0][1] == "entry-4900"
    older, _offset = read_log_page_before(path, cursor, 50)
    assert len(older) == 50
    assert older[0][1] == "entry-4850"


def test_read_log_update_preserves_partial_line_between_worker_reads(tmp_path):
    path = tmp_path / "tor.log"
    path.write_bytes(b"first line\npartial")

    first = read_log_update(path, 0)
    assert first["new_lines"] == [(0, "first line")]
    assert first["pending_bytes"] == b"partial"

    with path.open("ab") as handle:
        handle.write(b"-continued\n")

    second = read_log_update(
        path,
        first["stream_offset"],
        first["pending_bytes"],
        first["pending_start_offset"],
        first["file_size"],
    )
    assert second["new_lines"] == [(len(b"first line\n"), "partial-continued")]
    assert second["pending_bytes"] == b""


def test_read_log_update_detects_compaction_from_cursor_anchor_when_file_grew(tmp_path):
    path = tmp_path / "tor.log"
    path.write_bytes(b"old-session\n" + b"old-entry\n" * 40)
    cursor = 180
    previous_size = path.stat().st_size
    previous_anchor = read_log_anchor(path, cursor)
    assert previous_anchor

    # Compaction/clear followed by a burst can make the new file larger than
    # both the old cursor and the previous file size before the next poll.
    path.write_bytes(b"new-session\n" + b"new-entry\n" * 80)
    assert path.stat().st_size > previous_size
    assert path.stat().st_size > cursor

    update = read_log_update(
        path,
        cursor,
        b"stale-partial-line",
        cursor - 18,
        previous_size,
        previous_anchor,
    )

    assert update["truncated"] is True
    assert update["new_lines"][0] == (0, "new-session")
    assert update["pending_bytes"] == b""
    assert update["stream_offset"] == path.stat().st_size
    assert update["stream_anchor"] == read_log_anchor(path, path.stat().st_size)


def test_read_log_update_detects_compaction_when_new_file_is_larger_than_old_cursor(tmp_path):
    path = tmp_path / "tor.log"
    path.write_bytes(b"old-" * 300)
    previous_size = path.stat().st_size
    cursor = 240

    path.write_bytes(b"new-session\n" + b"recent\n" * 20)
    update = read_log_update(
        path,
        cursor,
        b"old-pending",
        200,
        previous_size,
    )

    assert update["truncated"] is True
    assert update["new_lines"][0] == (0, "new-session")
    assert update["stream_offset"] > 0


def test_live_log_viewer_has_a_clear_confirmation_and_bounded_buffer():
    from pathlib import Path
    import ast

    source = (Path(__file__).resolve().parents[1] / "src/ui_/window/tor_log_dialog.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    assert "clear_log_history" in names
    assert "_line_limit_changed" in names
    assert "load_older" in names
    assert "_poll_file" in names
    assert "QMessageBox.question" in source
    assert "AVAILABLE_LINE_LIMITS = (500, 1000, 2000, 5000)" in source
    assert "QThreadPool(self)" in source
    assert "_LogReadWorker" in source
    assert "read_log_update" in source
    poll = source[source.index("def _poll_file") : source.index("def load_older")]
    assert "self.path.open" not in poll
    assert "self.path.stat" not in poll


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_replacing_current_privacy_placeholder_keeps_new_page_selected(qt_app):
    from PySide6.QtWidgets import QStackedWidget, QWidget

    from ui_.window.setting_window import SettingWindow

    stack = QStackedWidget()
    first_page = QWidget()
    privacy_placeholder = QWidget()
    last_page = QWidget()
    privacy_page = QWidget()

    stack.addWidget(first_page)
    stack.addWidget(privacy_placeholder)
    stack.addWidget(last_page)
    stack.setCurrentWidget(privacy_placeholder)
    assert stack.currentIndex() == 1

    SettingWindow._replace_settings_page_widget(
        stack, 1, privacy_placeholder, privacy_page
    )
    qt_app.processEvents()

    assert stack.count() == 3
    assert stack.currentIndex() == 1
    assert stack.currentWidget() is privacy_page
    assert stack.widget(0) is first_page
    assert stack.widget(2) is last_page

    stack.deleteLater()
    qt_app.processEvents()


def test_replacing_hidden_settings_placeholder_preserves_other_current_page(qt_app):
    from PySide6.QtWidgets import QStackedWidget, QWidget

    from ui_.window.setting_window import SettingWindow

    stack = QStackedWidget()
    first_page = QWidget()
    privacy_placeholder = QWidget()
    last_page = QWidget()
    privacy_page = QWidget()

    stack.addWidget(first_page)
    stack.addWidget(privacy_placeholder)
    stack.addWidget(last_page)
    stack.setCurrentWidget(last_page)

    SettingWindow._replace_settings_page_widget(
        stack, 1, privacy_placeholder, privacy_page
    )
    qt_app.processEvents()

    assert stack.currentWidget() is last_page
    assert stack.currentIndex() == 2
    assert stack.widget(1) is privacy_page

    stack.deleteLater()
    qt_app.processEvents()


def test_event_log_only_auto_scrolls_when_reader_is_near_tail(qt_app):
    from ui_.window.log_window import LogWindow

    event_log = LogWindow()
    event_log.resize(440, 260)
    event_log.show()
    try:
        for index in range(120):
            event_log.update_log(f"Older event {index:03d}")
        qt_app.processEvents()

        scroll_bar = event_log.text_edit.verticalScrollBar()
        assert scroll_bar.maximum() > 0

        # A reader who has moved well above the tail must stay at that position
        # while new events arrive.
        scroll_bar.setValue(0)
        qt_app.processEvents()
        previous_position = scroll_bar.value()
        event_log.update_log("New event while reading older entries")
        qt_app.processEvents()
        assert scroll_bar.value() == previous_position

        # A reader within two visible lines of the tail should continue following.
        near_tail = max(0, scroll_bar.maximum() - max(1, scroll_bar.singleStep()))
        scroll_bar.setValue(near_tail)
        qt_app.processEvents()
        event_log.update_log("New event while following the tail")
        qt_app.processEvents()
        assert scroll_bar.value() == scroll_bar.maximum()
    finally:
        event_log.close()
        event_log.deleteLater()
        qt_app.processEvents()


def _selected_color(editor, token: str) -> str:
    from PySide6.QtGui import QTextCursor

    text = editor.toPlainText()
    start = text.index(token)
    cursor = QTextCursor(editor.document())
    cursor.setPosition(start)
    cursor.setPosition(start + len(token), QTextCursor.MoveMode.KeepAnchor)
    return cursor.charFormat().foreground().color().name()


def test_both_log_views_highlight_timestamps_severity_and_network_details(
    qt_app, tmp_path
):
    from ui_.window.design import desktop_palette
    from ui_.window.log_window import LogWindow
    from ui_.window.tor_log_dialog import TorLogDialog

    event_log = LogWindow()
    event_log.apply_theme("dark")
    event_line = (
        "2026-12-05 13:45:12 [WARN] Bridge retrying at 127.0.0.1:9155"
    )
    event_log.update_log(event_line, level="warning")
    event_log.update_log("2026-12-05 13:45:13 [INFO] Event Log base text color")
    qt_app.processEvents()

    assert _selected_color(event_log.text_edit, "2026-12-05 13:45:12") == (
        event_log._token_palette()["muted"]
    )
    assert _selected_color(event_log.text_edit, "[WARN]") == (
        event_log._token_palette()["warning"]
    )
    assert _selected_color(event_log.text_edit, "127.0.0.1:9155") == (
        event_log._token_palette()["accent"]
    )
    assert _selected_color(event_log.text_edit, "Event Log base text color") == (
        desktop_palette("dark").text
    )

    # Recoloring after a theme switch must preserve the inline formatting,
    # rather than flattening every character back to the line's base color.
    event_log.apply_theme("light")
    assert _selected_color(event_log.text_edit, "[WARN]") == (
        desktop_palette("light").warning
    )
    assert _selected_color(event_log.text_edit, "Event Log base text color") == (
        desktop_palette("light").text
    )
    assert event_log._log_palette()["info"] == desktop_palette("light").text
    assert _selected_color(event_log.text_edit, "127.0.0.1:9155") == (
        event_log._token_palette()["accent"]
    )

    path = tmp_path / "tor.log"
    path.write_text(
        "Dec  5 13:45:12.123 [notice] Bootstrapped 100% (done): Done\n"
        "Dec  5 13:45:13.123 [warn] Bridge retrying at 127.0.0.1:9155\n",
        encoding="utf-8",
    )
    tor_log = TorLogDialog(None, path)
    try:
        from PySide6.QtTest import QTest
        import time

        deadline = time.monotonic() + 3.0
        while tor_log._read_busy and time.monotonic() < deadline:
            qt_app.processEvents()
            QTest.qWait(10)
        qt_app.processEvents()
        assert not tor_log._read_busy
        assert _selected_color(tor_log.log_view, "Dec  5 13:45:12.123") == (
            tor_log._token_palette()["muted"]
        )
        assert _selected_color(tor_log.log_view, "[notice]") == (
            tor_log._token_palette()["info"]
        )
        assert _selected_color(tor_log.log_view, "100%") == (
            tor_log._token_palette()["success"]
        )
        assert _selected_color(tor_log.log_view, "[warn]") == (
            tor_log._token_palette()["warning"]
        )
        assert _selected_color(tor_log.log_view, "127.0.0.1:9155") == (
            tor_log._token_palette()["accent"]
        )

        # A live dialog must recolor both stored QTextCharFormats and its
        # background/controls when the OS switches between dark and light.
        tor_log.apply_theme("dark")
        qt_app.processEvents()
        assert tor_log._dark is True
        assert tor_log._token_palette()["info"] == desktop_palette("dark").text
        assert _selected_color(tor_log.log_view, "[notice]") == (
            desktop_palette("dark").text
        )
        assert tor_log._colors["panel"] == desktop_palette("dark").field

        tor_log.apply_theme("light")
        qt_app.processEvents()
        assert tor_log._dark is False
        assert tor_log._token_palette()["info"] == desktop_palette("light").text
        assert _selected_color(tor_log.log_view, "[notice]") == (
            desktop_palette("light").text
        )
        assert _selected_color(tor_log.log_view, "[warn]") == (
            tor_log._token_palette()["warning"]
        )
        assert tor_log._colors["panel"] == desktop_palette("light").field

        # Switching back to dark must not recolor intentionally white button
        # foregrounds just because the light surface also uses #ffffff.
        tor_log.apply_theme("dark")
        stylesheet = tor_log.styleSheet()
        primary_rule = stylesheet.split(
            "QPushButton#dialogPrimaryButton {", 1
        )[1].split("}", 1)[0]
        surface_rule = stylesheet.split(
            "QFrame#dialogSurface {", 1
        )[1].split("}", 1)[0]
        assert "color: #ffffff" in primary_rule
        assert f"background: {desktop_palette('dark').surface};" in surface_rule
    finally:
        tor_log._timer.stop()
        tor_log.close()
        tor_log.deleteLater()

    event_log.deleteLater()
    qt_app.processEvents()



def test_event_log_theme_switch_reuses_cached_highlight_spans(qt_app, monkeypatch):
    import ui_.window.log_window as log_window_module
    from ui_.window.design import desktop_palette
    from ui_.window.log_window import LogWindow

    event_log = LogWindow()
    try:
        event_log.apply_theme("dark")
        for index in range(250):
            event_log.update_log(
                f"🔒 2026-12-12 20:20:{index:02d} [WARN] "
                f"Bridge retrying at 127.0.0.1:{9000 + index}",
                level="warning",
            )

        def unexpected_reparse(_text):
            pytest.fail("A theme switch reparsed a cached Event Log line.")

        # New entries are parsed once on append. Recoloring must use the
        # QTextBlockUserData cache instead of running the token regexes again.
        monkeypatch.setattr(
            log_window_module,
            "collect_log_token_spans",
            unexpected_reparse,
        )
        event_log.apply_theme("light")
        assert event_log._theme_recolor_pending
        assert event_log._theme_recolor_block_count <= 64
        from PySide6.QtTest import QTest
        import time

        deadline = time.monotonic() + 3.0
        while event_log._theme_recolor_pending and time.monotonic() < deadline:
            qt_app.processEvents()
            QTest.qWait(1)
        qt_app.processEvents()
        assert not event_log._theme_recolor_pending

        assert event_log.text_edit.document().blockCount() == 250
        assert _selected_color(event_log.text_edit, "[WARN]") == (
            desktop_palette("light").warning
        )
        assert _selected_color(event_log.text_edit, "127.0.0.1:9000") == (
            event_log._token_palette()["accent"]
        )
    finally:
        event_log.close()
        event_log.deleteLater()
        qt_app.processEvents()


def test_hidden_event_log_is_rethemed_when_drawer_is_opened(qt_app):
    from types import SimpleNamespace

    from config import CONFIG
    from ui_.window.proxy_window import ProxyWindow

    calls = []
    shell = SimpleNamespace(
        logs_open=False,
        _apply_home_theme=lambda mode: calls.append(("home", mode)),
        logs_widget=SimpleNamespace(
            apply_theme=lambda mode: calls.append(("logs", mode))
        ),
        btn_log=SimpleNamespace(setChecked=lambda checked: calls.append(("checked", checked))),
        _sync_logs_overlay_mode=lambda: False,
        _logs_overlay_mode=False,
        _logs_drawer_width=lambda: 260,
        _logs_last_docked_width=0,
        _start_logs_animation=lambda prop, value: calls.append(("animation", prop, value)),
        height=lambda: 700,
    )

    # A closed drawer is deliberately skipped during ordinary Home theme work.
    ProxyWindow.apply_theme(shell, "light")
    assert calls == [("home", "light")]

    # Opening it catches up its palette before the drawer is shown.
    calls.clear()
    ProxyWindow.show_logs(shell)
    assert ("logs", CONFIG["mode"]) in calls
    assert ("checked", True) in calls
    assert shell.logs_open is True

    # Subsequent theme changes recolor the open drawer as part of Home theming.
    calls.clear()
    ProxyWindow.apply_theme(shell, "dark")
    assert calls == [("home", "dark"), ("logs", "dark")]



def test_settings_theme_styles_only_the_active_content_tree(qt_app):
    from ui_.window.setting_window import SettingWindow

    settings = SettingWindow()
    try:
        # The Settings root keeps only its fixed transparent canvas rule;
        # dynamic control colors stay scoped to the currently active page.
        assert settings.styleSheet() == (
            "QWidget#settingsWindowRoot { background: transparent; border: none; }"
        )
        assert settings.first_page.styleSheet()
        assert settings.tor_page.styleSheet() == ""

        settings.apply_theme("light")
        assert "QLineEdit" in settings.first_page.styleSheet()
        assert settings.tor_page.styleSheet() == ""

        settings.page_setting.setCurrentIndex(settings.TOR_PAGE_INDEX)
        settings._activate_settings_page(settings.TOR_PAGE_INDEX)
        assert "QLineEdit" in settings.tor_page.styleSheet()
    finally:
        settings.close()
        settings.deleteLater()
        qt_app.processEvents()


def test_privacy_tabs_construct_only_the_requested_rule_view(qt_app, monkeypatch):
    import sys
    from types import ModuleType

    from PySide6.QtWidgets import QWidget

    from ui_.window.setting_window import SettingWindow, _SettingsPageLoadingWidget

    class FakeExcludeHostsWindow(QWidget):
        pass

    fake_module = ModuleType("ui_.window.exclude_host_window")
    fake_module.ExcludeHostsWindow = FakeExcludeHostsWindow
    monkeypatch.setitem(sys.modules, "ui_.window.exclude_host_window", fake_module)

    settings = SettingWindow()
    try:
        settings._ensure_settings_page_initialized(settings.PRIVACY_PAGE_INDEX)
        assert settings.privacy_tabs is not None
        assert settings.privacy_tabs.count() == 3
        assert settings.block_hosts_page is None
        assert settings.exclude_hosts_page is None
        assert settings.exclude_apps_page is None
        assert all(
            isinstance(settings.privacy_tabs.widget(index), _SettingsPageLoadingWidget)
            for index in range(3)
        )

        settings.page_setting.setCurrentIndex(settings.PRIVACY_PAGE_INDEX)
        settings.privacy_tabs.setCurrentIndex(1)
        from PySide6.QtTest import QTest
        import time

        deadline = time.monotonic() + 3.0
        while settings.exclude_hosts_page is None and time.monotonic() < deadline:
            qt_app.processEvents()
            QTest.qWait(1)
        qt_app.processEvents()

        assert isinstance(settings.exclude_hosts_page, FakeExcludeHostsWindow)
        assert settings.privacy_tabs.widget(1) is settings.exclude_hosts_page
        assert settings.block_hosts_page is None
        assert settings.exclude_apps_page is None
        assert isinstance(settings.privacy_tabs.widget(0), _SettingsPageLoadingWidget)
        assert isinstance(settings.privacy_tabs.widget(2), _SettingsPageLoadingWidget)
    finally:
        settings.close()
        settings.deleteLater()
        qt_app.processEvents()


@pytest.mark.parametrize(
    ("module_name", "class_name", "icon_name"),
    [
        ("ui_.window.block_host_window", "BlcokHostsWindow", "fa6s.shield-halved"),
        ("ui_.window.exclude_host_window", "ExcludeHostsWindow", "fa6s.route"),
    ],
)
def test_host_rule_theme_refresh_reuses_one_icon_for_all_rows(
    qt_app, monkeypatch, module_name, class_name, icon_name
):
    import importlib
    from types import SimpleNamespace

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QListWidget, QListWidgetItem

    from config import CONFIG
    from ui_.window.design import desktop_palette

    module = importlib.import_module(module_name)
    host_list = QListWidget()
    for index in range(50):
        host_list.addItem(QListWidgetItem(f"host-{index}.example"))
    owner = SimpleNamespace(hosts_list=host_list, _rule_icon_name=icon_name)
    calls = []

    def create_icon(name, *, color):
        calls.append((name, color))
        return QIcon()

    monkeypatch.setattr(module.qta, "icon", create_icon)
    getattr(module, class_name)._update_hosts_list_icons(owner)

    assert calls == [(icon_name, desktop_palette(CONFIG["mode"]).accent)]
    host_list.deleteLater()
    qt_app.processEvents()


def test_event_log_icon_buttons_have_accessible_names(qt_app):
    from ui_.window.log_window import LogWindow

    event_log = LogWindow()
    try:
        assert event_log.btn_clear.accessibleName() == "Clear visible event log"
        assert event_log.btn_close.accessibleName() == "Close event log"
        assert event_log.btn_open_tor_log.accessibleName() == "Open live Tor log file"
    finally:
        event_log.close()
        event_log.deleteLater()
        qt_app.processEvents()
