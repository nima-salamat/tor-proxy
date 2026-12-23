from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_bridges_page_does_not_persist_settings_or_construct_qr_scanner():
    source = (ROOT / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    imports = source[:source.index("logger = logging.getLogger")]

    assert "from ui_.window.qrcode_widget import QrCodeFloatingWindow" not in imports

    bridge_start = source.index("    def initialize_bridges_page(self):")
    bridge_end = source.index("    def show_bridge_help_menu(self):", bridge_start)
    bridge_init = source[bridge_start:bridge_end]
    assert "CONFIG.update_many" not in bridge_init
    assert "self.set_bridges()" not in bridge_init
    assert "QrCodeFloatingWindow" not in bridge_init
    assert "self.threadpool = QThreadPool(self)" not in bridge_init
    assert "self._refresh_bridge_cards(" in bridge_init
    assert "self._saved_bridge_records" in bridge_init

    qr_start = source.index("    def show_qrcode(self):")
    qr_end = source.index("    def MaxCircuitDirtiness_changed", qr_start)
    qr_handler = source[qr_start:qr_end]
    assert "from ui_.window.qrcode_widget import QrCodeFloatingWindow" in qr_handler
    assert "QrCodeFloatingWindow(self)" in qr_handler


def test_settings_bridge_initialization_refreshes_the_saved_snapshot():
    source = (ROOT / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    start = source.index("    def initialize_bridges_page(self):")
    end = source.index("    def show_bridge_help_menu(self):", start)
    initializer = source[start:end]

    assert 'CONFIG.get("bridges", "")' in initializer
    assert 'CONFIG.get("bridge_transport", "direct")' in initializer
    assert 'CONFIG.get("bridge_profiles", {})' in initializer
    assert "parse_bridge_text(initial_bridge_text)" in initializer


def test_home_initial_responsive_layout_is_deferred_until_geometry_is_ready():
    source = (ROOT / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    start = source.index("class ProxyWindow(QWidget):")
    init_start = source.index("    def __init__", start)
    init_end = source.index("\n    def ", init_start + len("    def __init__"))
    constructor = source[init_start:init_end]

    assert "self._update_home_responsive_layout()" not in constructor
    assert "QTimer.singleShot(0, self._update_home_responsive_layout)" in constructor


def test_application_startup_uses_stdlib_os_lock_without_portalocker():
    application = (ROOT / "src/torproxy/application.py").read_text(encoding="utf-8")
    metadata = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")

    assert "from torproxy.instance_lock import" in application
    assert "portalocker" not in application
    assert "portalocker" not in metadata
    assert "portalocker" not in requirements


def test_window_constructor_does_not_repeat_the_initial_global_state_refresh():
    source = (ROOT / "src/ui.py").read_text(encoding="utf-8")
    start = source.index("    def __init__(self, startup_context")
    end = source.index("\n    def _refresh_activity_status", start)
    constructor = source[start:end]

    assert "self._show_page(self.PAGE_HOME)" in constructor
    assert "self._state_timer.timeout.connect(self._update_global_state)" in constructor
    assert "self._update_global_state()" not in constructor
    assert "Window construction breakdown:" in constructor
