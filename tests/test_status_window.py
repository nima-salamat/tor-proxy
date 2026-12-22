from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_connection_pipeline_uses_each_real_tor_lifecycle_phase():
    pytest.importorskip("PySide6")
    from ui_.window.status_window import derive_connection_phase

    def phase(**overrides):
        values = {
            "running": False,
            "connected": False,
            "stopping": False,
            "failed": False,
            "connect_busy": False,
            "tor_state": "STOPPED",
            "instances": [],
            "ready_instances": 0,
        }
        values.update(overrides)
        return derive_connection_phase(**values)

    assert phase(connect_busy=True)["index"] == 0
    assert phase(
        running=True, tor_state="STARTING", instances=[{"state": "starting"}]
    )["index"] == 1
    assert phase(
        running=True, tor_state="BOOTSTRAPPING", instances=[{"state": "bootstrapping"}]
    )["index"] == 2
    assert phase(
        running=True, instances=[{"state": "ready-checking"}]
    )["index"] == 3
    connected = phase(
        running=True,
        connected=True,
        tor_state="READY",
        instances=[{"state": "healthy", "healthy": True}],
        ready_instances=1,
    )
    assert connected["index"] == 4
    assert connected["key"] == "connected"
    assert phase(stopping=True)["key"] == "stopping"
    assert phase(failed=True)["key"] == "failed"


def test_status_page_is_lazy_and_reuses_the_home_connect_action():
    repository = Path(__file__).resolve().parents[1]
    app = (repository / "src/ui.py").read_text(encoding="utf-8")
    deferred = (
        repository / "src/ui_/window/mixins/deferred_pages.py"
    ).read_text(encoding="utf-8")
    proxy = (
        repository / "src/ui_/window/proxy_window.py"
    ).read_text(encoding="utf-8")
    status = (
        repository / "src/ui_/window/status_window.py"
    ).read_text(encoding="utf-8")
    pulse = (repository / "src/ui_/btn/pulse_button.py").read_text(encoding="utf-8")

    assert "PAGE_STATUS = 8" in app
    assert "def _show_status_page(self):" in app
    assert "StatusWindow(self.proxyWidget, self)" in deferred
    assert "self.home_status_button" in proxy
    assert "set_floating_button(self.home_status_button)" in proxy
    assert "def set_floating_button(" in pulse
    assert 'getattr(self.proxy_widget, "_toggle", None)' in status
    assert "pool_health_snapshot" in status
    assert "bootstrap_progress" in status
    assert "bridges" in status
    assert "latency_ms" in status


def test_active_bridge_badges_require_a_built_circuit_identity():
    repository = Path(__file__).resolve().parents[1]
    runner = (repository / "src/tor.py").read_text(encoding="utf-8")
    manager = (
        repository / "src/torproxy/tor_manager.py"
    ).read_text(encoding="utf-8")
    assert "bridge_identity_fingerprint(str(record))" in runner
    assert '"active": bool(fingerprint and fingerprint in active_fingerprints)' in runner
    assert "get_active_bridge_fingerprints" in manager
    assert 'if status != "BUILT":' in manager



@pytest.fixture
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_status_page_renders_live_workers_and_partial_readiness(qt_app):
    from ui_.window.status_window import StatusWindow

    snapshot = {
        "ready_instances": 1,
        "total_instances": 2,
        "bridge_mode": "custom",
        "instances": [
            {
                "index": 1,
                "state": "healthy",
                "healthy": True,
                "latency_ms": 42.0,
                "bridge_count": 1,
                "bridges": [
                    {
                        "transport": "obfs4",
                        "endpoint": "192.0.2.10:443",
                        "fingerprint_hint": "A1B2C3D4",
                        "active": True,
                    }
                ],
                "bootstrap_progress": 100,
                "active_connections": 2,
                "consecutive_failures": 0,
            },
            {
                "index": 2,
                "state": "bootstrapping",
                "healthy": False,
                "latency_ms": None,
                "bridge_count": 1,
                "bridges": [
                    {
                        "transport": "webtunnel",
                        "endpoint": "192.0.2.11:443",
                        "fingerprint_hint": "E5F6A7B8",
                        "active": False,
                    }
                ],
                "bootstrap_progress": 45,
                "active_connections": 0,
                "consecutive_failures": 0,
                "detail": "Waiting for Tor bootstrap.",
            },
        ],
    }
    proxy = SimpleNamespace(
        running=True,
        connected=True,
        _stopping=False,
        failed=False,
        _connect_operation_busy=False,
        _connect_prerequisites_ready=True,
        _system_tunnel_busy=False,
        _toggle=lambda: None,
        tor=SimpleNamespace(
            pool_health_snapshot=snapshot,
            state="READY",
            bridge_mode="custom",
            builtin_bridge="",
        ),
    )
    page = StatusWindow(proxy)
    page.resize(900, 700)
    page.show()
    qt_app.processEvents()

    assert page.state_pill.text() == "PARTIALLY CONNECTED"
    assert page.state_pill.property("connectionState") == "partial"
    assert page.overall_progress.value() == 50
    assert len(page._instance_cards) == 2
    assert page._instance_cards[1].state.text() == "LIVE"
    assert page._instance_cards[2].progress.value() == 45
    assert page._metric_values["active_bridges"].text() == "1 / 2"

    page.hide()
    page.close()
    qt_app.processEvents()
