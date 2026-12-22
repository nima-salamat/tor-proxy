from __future__ import annotations

from pathlib import Path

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
