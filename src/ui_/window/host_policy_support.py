"""Shared search and live System Tunnel policy-application helpers."""
from __future__ import annotations

import qtawesome as qta
from PySide6.QtCore import QEvent, QSize, Qt, QThreadPool
from PySide6.QtWidgets import QLabel, QLineEdit

from ui_.window.dialogs import QMessageBox
from ui_.window.i18n import set_localized_text
from ui_.worker.worker import Worker


class HostSearchLineEdit(QLineEdit):
    """Search field with a manually centered leading icon in LTR and RTL layouts."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._search_icon = QLabel(self)
        self._search_icon.setFixedSize(16, 16)
        self._search_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._search_icon.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self._search_icon.setPixmap(
            qta.icon("fa6s.magnifying-glass", color="#8c98a8").pixmap(QSize(16, 16))
        )
        self._update_search_icon_geometry()

    def _update_search_icon_geometry(self) -> None:
        rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        self.setTextMargins(8 if rtl else 31, 0, 31 if rtl else 8, 0)
        x = self.width() - 25 if rtl else 9
        y = max(0, (self.height() - self._search_icon.height()) // 2)
        self._search_icon.move(x, y)
        self._search_icon.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_search_icon_geometry()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.LayoutDirectionChange:
            self._update_search_icon_geometry()


class HostPolicyTunnelApplier:
    """Apply saved host rules to a live TUN by restarting only the verified tunnel."""

    def __init__(self, page, status_label):
        self._page = page
        self._status_label = status_label
        self._thread_pool = QThreadPool(page)
        self._thread_pool.setMaxThreadCount(1)
        self._worker = None
        self._home = None

    def _status(self, message: str) -> None:
        set_localized_text(self._status_label, message)

    def apply_saved_change(self) -> None:
        """Proxy/SOCKS changes are live; ask before reloading an active System Tunnel."""
        self._status(
            "Saved. New HTTP/SOCKS5 proxy and SOCKS gateway connections use the updated host policy immediately. Existing TCP sessions keep their current route."
        )
        settings_window = getattr(self._page, "_parent", None)
        application_window = getattr(settings_window, "_parent", None)
        home = getattr(application_window, "proxyWidget", None)
        manager = getattr(home, "system_tunnel_manager", None)
        if manager is None:
            self._status(
                "Saved. Proxy and SOCKS gateway use the new host policy on new connections. System Tunnel will load it the next time it starts."
            )
            return

        try:
            state = manager.status()
        except Exception:
            self._status(
                "Saved, but System Tunnel state could not be verified. No automatic restart was attempted."
            )
            return

        if not state.get("active"):
            if not state.get("verified", True):
                self._status(
                    "Saved, but System Tunnel state is not verified. No automatic restart was attempted."
                )
            else:
                self._status(
                    "Saved. Proxy and SOCKS gateway use the new host policy on new connections. System Tunnel will load it the next time it starts."
                )
            return
        if not state.get("verified"):
            self._status(
                "Saved, but System Tunnel state is not verified. No automatic restart was attempted."
            )
            return

        if (
            getattr(home, "_system_tunnel_busy", False)
            or getattr(home, "_stopping", False)
            or getattr(home, "_connect_operation_busy", False)
            or self._worker is not None
        ):
            self._status(
                "Saved. A Tor or tunnel operation is already running; restart System Tunnel after it finishes to apply host rules."
            )
            return

        reply = QMessageBox.question(
            self._page,
            "Apply host rules to System Tunnel now?",
            "System Tunnel is active. Restart only the tunnel to apply updated blocked/excluded hosts? Existing tunnel connections will be interrupted briefly; Tor and HTTP Proxy will stay running.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            self._status(
                "Saved. Proxy and SOCKS gateway use the new host policy on new connections. System Tunnel will load it the next time it starts."
            )
            return

        tor = getattr(home, "tor", None)
        socks_port = getattr(tor, "socks_port", None)
        tor_executables = [
            str(path)
            for path in (
                getattr(tor, "tor_path", None),
                getattr(tor, "lyrebird_path", None),
            )
            if path
        ]
        if not socks_port or not tor_executables:
            self._status(
                "Saved, but Tor's verified SOCKS endpoint or executable paths are unavailable. Restart the tunnel manually after Tor is ready."
            )
            return

        home._system_tunnel_busy = True
        self._home = home
        self._status("Restarting System Tunnel to apply updated host rules…")
        worker = Worker(
            self._restart_system_tunnel_worker,
            manager,
            int(socks_port),
            tor_executables,
        )
        worker.signals.finished.connect(self._on_restart_finished)
        worker.signals.error.connect(self._on_restart_failed)
        worker.signals.cancelled.connect(self._on_restart_failed)
        self._worker = worker
        self._thread_pool.start(worker)

    @staticmethod
    def _restart_system_tunnel_worker(manager, socks_port, tor_executables):
        state = manager.status()
        if not state.get("active") or not state.get("verified"):
            raise RuntimeError(
                str(state.get("detail") or "System Tunnel is no longer active and verified.")
            )

        manager.stop()
        try:
            manager.start(socks_port, tor_executables=tor_executables)
        except Exception as exc:
            raise RuntimeError(
                "System Tunnel was stopped, but could not be restarted with the new host rules. "
                f"Tor and the HTTP proxy remain running. Details: {exc}"
            ) from exc
        return True

    def _finish_restart(self) -> None:
        home = self._home
        self._home = None
        self._worker = None
        if home is not None:
            home._system_tunnel_busy = False
            refresh_hint = getattr(home, "_update_tunnel_hint", None)
            if callable(refresh_hint):
                refresh_hint()

    def _on_restart_finished(self, _result) -> None:
        self._finish_restart()
        self._status("System Tunnel host rules are now active.")
        settings_window = getattr(self._page, "_parent", None)
        application_window = getattr(settings_window, "_parent", None)
        home = getattr(application_window, "proxyWidget", None)
        logs = getattr(home, "logs_widget", None)
        if logs is not None:
            logs.update_log("System Tunnel restarted to apply host rules.", level="success")

    def _on_restart_failed(self, detail) -> None:
        self._finish_restart()
        self._status("System Tunnel could not apply the updated host rules.")
        settings_window = getattr(self._page, "_parent", None)
        application_window = getattr(settings_window, "_parent", None)
        home = getattr(application_window, "proxyWidget", None)
        logs = getattr(home, "logs_widget", None)
        if logs is not None:
            logs.update_log(
                f"System Tunnel could not apply the updated host rules: {detail}",
                level="error",
            )
        QMessageBox.warning(
            self._page,
            "System Tunnel restart failed",
            str(detail),
        )
