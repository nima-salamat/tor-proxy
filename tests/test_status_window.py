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


def test_set_proxy_is_the_final_optional_connection_stage(qt_app):
    pytest.importorskip("PySide6")
    from ui_.window.status_window import StatusPipeline, derive_connection_phase

    common = {
        "running": True,
        "connected": True,
        "stopping": False,
        "failed": False,
        "connect_busy": False,
        "tor_state": "READY",
        "instances": [{"state": "healthy", "healthy": True}],
        "ready_instances": 1,
        "proxy_enabled": True,
    }
    applying = derive_connection_phase(**common, proxy_busy=True)
    assert applying["key"] == "applying_proxy"
    assert applying["index"] == 5

    failed = derive_connection_phase(
        **common, proxy_busy=False, proxy_applied=False,
        proxy_error="The local HTTP listener is unavailable.",
    )
    assert failed["key"] == "proxy_failed"
    assert failed["index"] == 5

    applied = derive_connection_phase(
        **common, proxy_busy=False, proxy_applied=True,
    )
    assert applied["key"] == "connected_proxy"
    assert applied["index"] == 5

    pipeline = StatusPipeline()
    assert pipeline._step_frames[5].isHidden()
    pipeline.set_proxy_enabled(True)
    assert not pipeline._step_frames[5].isHidden()
    pipeline.set_step(5, "applying_proxy")
    assert pipeline._step_frames[5].property("stepState") == "active"
    pipeline.set_step(5, "proxy_failed")
    assert pipeline._step_frames[5].property("stepState") == "failed"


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
    assert "set_floating_button( self.home_status_button )" in " ".join(proxy.split())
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


def test_status_page_renders_live_workers_and_partial_readiness(qt_app, monkeypatch):
    import ui_.window.status_window as status_module
    from ui_.window.status_window import StatusWindow

    monkeypatch.setattr(
        status_module, "CONFIG", {"mode": "dark", "system_proxy_auto": False}
    )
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
        _system_proxy_action_busy=False,
        _system_proxy_last_error="",
        proxy_set=False,
        _system_proxy_route_may_use_local_listener=False,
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

    snapshot["ready_instances"] = 0
    snapshot["total_instances"] = 0
    snapshot["instances"] = []
    page.refresh_status()
    qt_app.processEvents()
    assert not page._instance_cards
    assert page.instances_grid.indexOf(page.instances_empty) >= 0

    snapshot["ready_instances"] = 1
    snapshot["total_instances"] = 2
    snapshot["instances"] = [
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
        },
    ]
    page.refresh_status()
    qt_app.processEvents()
    assert len(page._instance_cards) == 2

    page.hide()
    page.close()
    qt_app.processEvents()


def test_instance_bridge_preview_fills_two_by_two_grid(qt_app):
    from PySide6.QtWidgets import QLabel, QPushButton
    from ui_.window.status_window import StatusInstanceCard

    card = StatusInstanceCard()
    bridges = [
        {
            "transport": "obfs4",
            "endpoint": f"192.0.2.{index}:443",
            "fingerprint_hint": f"FINGER{index:02d}",
            "active": index == 4,
        }
        for index in range(1, 5)
    ]
    card.set_snapshot(
        {
            "index": 1,
            "state": "healthy",
            "healthy": True,
            "latency_ms": 33.0,
            "active_connections": 1,
            "consecutive_failures": 0,
            "bridge_count": 4,
            "bridges": bridges,
            "bootstrap_progress": 100,
        },
        bridge_mode="custom",
    )

    assert card.findChild(QPushButton, "statusBridgeMore") is None
    assert len(card.findChildren(QLabel, "statusBridgeEndpoint")) == 4
    occupied = set()
    for position in range(card.bridge_layout.count()):
        row, column, row_span, column_span = card.bridge_layout.getItemPosition(position)
        if card.bridge_layout.itemAt(position).widget() is not None:
            occupied.add((row, column))
    assert occupied == {(0, 0), (0, 1), (1, 0), (1, 1)}


def test_instance_bridge_more_button_expands_after_four_visible_cards(qt_app):
    from PySide6.QtWidgets import QLabel, QPushButton
    from PySide6.QtCore import QCoreApplication, QEvent
    from ui_.window.status_window import StatusInstanceCard

    card = StatusInstanceCard()
    bridges = [
        {
            "transport": "obfs4",
            "endpoint": f"192.0.2.{index}:443",
            "fingerprint_hint": f"FINGER{index:02d}",
            "active": index == 5,
        }
        for index in range(1, 6)
    ]
    card.set_snapshot(
        {
            "index": 1,
            "state": "healthy",
            "healthy": True,
            "latency_ms": 33.0,
            "active_connections": 1,
            "consecutive_failures": 0,
            "bridge_count": 5,
            "bridges": bridges,
            "bootstrap_progress": 100,
        },
        bridge_mode="custom",
    )
    button = card.findChild(QPushButton, "statusBridgeMore")
    assert button is not None
    assert button.text() == "+1 more"
    assert len(card.findChildren(QLabel, "statusBridgeEndpoint")) == 4

    button.click()
    qt_app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt_app.processEvents()
    assert len(card.findChildren(QLabel, "statusBridgeEndpoint")) == 5
    button = card.findChild(QPushButton, "statusBridgeMore")
    assert button is not None and button.text() == "Show less"
    row, column, row_span, column_span = card.bridge_layout.getItemPosition(
        card.bridge_layout.indexOf(button)
    )
    assert (row, column, row_span, column_span) == (2, 1, 1, 1)

    button.click()
    qt_app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt_app.processEvents()
    assert len(card.findChildren(QLabel, "statusBridgeEndpoint")) == 4
    card.close()


def test_status_page_shows_set_proxy_stage_until_os_confirms_it(qt_app, monkeypatch):
    import ui_.window.status_window as status_module
    from ui_.window.status_window import StatusWindow

    monkeypatch.setattr(
        status_module, "CONFIG",
        {"mode": "dark", "system_proxy_auto": True, "system_proxy_mode": "unchanged"},
    )
    snapshot = {
        "ready_instances": 1,
        "total_instances": 1,
        "instances": [
            {
                "index": 1,
                "state": "healthy",
                "healthy": True,
                "latency_ms": 40.0,
                "bridge_count": 0,
                "bridges": [],
                "bootstrap_progress": 100,
                "active_connections": 0,
                "consecutive_failures": 0,
            }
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
        _system_proxy_action_busy=True,
        _system_proxy_last_error="",
        _system_proxy_route_may_use_local_listener=False,
        proxy_set=False,
        _toggle=lambda: None,
        tor=SimpleNamespace(pool_health_snapshot=snapshot, state="READY"),
    )
    page = StatusWindow(proxy)
    page.resize(900, 700)
    page.show()
    qt_app.processEvents()

    assert page.state_pill.property("connectionState") == "applying_proxy"
    assert not page.pipeline._step_frames[5].isHidden()
    assert page.pipeline._step_frames[5].property("stepState") == "active"
    assert page.overall_progress.minimum() == 0
    assert page.overall_progress.maximum() == 0

    proxy._system_proxy_action_busy = False
    proxy.proxy_set = True
    page.refresh_status()
    assert page.state_pill.property("connectionState") == "connected_proxy"
    assert page.pipeline._step_frames[5].property("stepState") == "complete"

    page.hide()
    page.close()
    qt_app.processEvents()
