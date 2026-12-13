from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_runtime_python_sources_live_under_src_except_for_the_bootstrap():
    root_modules = (
        "config.py",
        "proxy.py",
        "set_proxy.py",
        "tor.py",
        "ui.py",
        "updater.py",
        "utils.py",
        "whatismyip.py",
        "ui_",
    )
    assert (ROOT / "main.py").is_file()
    assert all(not (ROOT / module).exists() for module in root_modules)
    assert (ROOT / "src" / "torproxy" / "application.py").is_file()
    assert (ROOT / "src" / "torproxy" / "http_proxy_runner.py").is_file()
    assert (ROOT / "src" / "ui.py").is_file()
    assert (ROOT / "src" / "ui_" / "window").is_dir()
    assert (ROOT / "src" / "ui_" / "window" / "mixins" / "deferred_pages.py").is_file()


def test_root_entrypoint_only_bootstraps_src_and_delegates():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "sys.path.insert(0, str(SRC_ROOT))" in source
    assert "from torproxy.application import main" in source
    assert "raise SystemExit(main())" in source
    assert "QApplication" not in source
    assert "def configure_logging" not in source

    tor_adapter = (ROOT / "src" / "tor.py").read_text(encoding="utf-8")
    runner = (ROOT / "src" / "torproxy" / "http_proxy_runner.py").read_text(encoding="utf-8")
    assert "from torproxy.http_proxy_runner import Runner as _HttpProxyRunner" in tor_adapter
    assert "class Runner(_HttpProxyRunner):" in tor_adapter
    assert "class Runner:" in runner
    assert "class Runner:" not in tor_adapter
    assert 'self.http_enabled = bool(self._config["http_proxy_enabled"])' in runner
    assert 'CONFIG["http_proxy_enabled"]' not in runner


def test_resource_paths_resolve_from_repository_root_after_src_move():
    import sys

    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    from config import APP_ROOT
    from utils import resource_path

    assert APP_ROOT.resolve() == ROOT.resolve()
    assert Path(resource_path("assets/icon.png")).is_file()


def test_reusable_ui_widgets_are_split_into_focused_modules_and_reexported():
    import sys

    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))

    import ui
    from ui_.widgets import chrome, navigation, overlays
    from ui_.window import native_geometry

    assert ui.TopMenuBar is chrome.TopMenuBar
    assert ui.TopStatusButton is chrome.TopStatusButton
    assert ui.GlassNavigationButton is navigation.GlassNavigationButton
    assert ui.TrayPopupFrame is overlays.TrayPopupFrame
    assert ui.NativeClientSurface is overlays.NativeClientSurface
    assert ui.WindowFrameOverlay is overlays.WindowFrameOverlay
    assert ui._native_resize_hit_test is native_geometry._native_resize_hit_test
    assert ui._native_titlebar_hit_test is native_geometry._native_titlebar_hit_test

    source = (ROOT / "src" / "ui.py").read_text(encoding="utf-8")
    assert "class Window(DeferredPagesMixin, QMainWindow):" in source
    assert "class TopMenuBar" not in source
    assert "class TopStatusButton" not in source
    assert "class GlassNavigationButton" not in source
    assert "class WindowFrameOverlay" not in source



def test_deferred_page_lifecycle_is_a_window_mixin_and_public_methods_are_preserved():
    import sys

    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))

    import ui
    from ui_.window.mixins.deferred_pages import DeferredPagesMixin

    assert issubclass(ui.Window, DeferredPagesMixin)
    assert ui.Window.start_deferred_startup.__module__ == DeferredPagesMixin.__module__
    assert callable(ui.Window._request_deferred_page)
    assert callable(ui.Window._construct_active_deferred_page)

    source = (ROOT / "src" / "ui.py").read_text(encoding="utf-8")
    assert "class Window(DeferredPagesMixin, QMainWindow):" in source
    assert "def start_deferred_startup" not in source
    assert "def _construct_active_deferred_page" not in source
