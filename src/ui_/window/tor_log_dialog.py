"""Live, bounded and paginated viewer for Tor's on-disk log."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from config import CONFIG
from torproxy.log_reader import read_log_page_before, read_log_snapshot, read_log_update
from ui_.window.design import desktop_palette
from ui_.window.log_highlighting import apply_log_token_highlighting
from ui_.window.dialogs import QMessageBox, StandardButton, _FramelessDialog
from ui_.window.i18n import set_localized_text

logger = logging.getLogger(__name__)

DEFAULT_MAX_VISIBLE_LINES = 2000
AVAILABLE_LINE_LIMITS = (500, 1000, 2000, 5000)
PAGE_SIZE = 500
INITIAL_TAIL_LINES = 500
POLL_INTERVAL_MS = 400


class _LogReadSignals(QObject):
    finished = Signal(str, object)
    failed = Signal(str, str)


class _LogReadWorker(QRunnable):
    """Run bounded file reads without touching Qt widgets."""

    def __init__(self, action: str, function, *args):
        super().__init__()
        self.action = str(action)
        self.function = function
        self.args = args
        self.signals = _LogReadSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = self.function(*self.args)
        except Exception as exc:
            logger.exception("Tor log background operation failed (%s).", self.action)
            self.signals.failed.emit(self.action, f"{type(exc).__name__}: {exc}")
        else:
            self.signals.finished.emit(self.action, result)


def _clear_tor_log_file(path: Path, manager=None) -> int:
    """Clear a Tor log on a worker thread and return its resulting size."""
    if manager is not None and callable(getattr(manager, "clear_log_file", None)):
        manager.clear_log_file()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb"):
            pass
    try:
        return int(path.stat().st_size)
    except OSError:
        return 0


class TorLogDialog(_FramelessDialog):
    """Stream the current tor.log file with bounded rendering and older-page loading."""

    def __init__(self, parent: QWidget | None, path: str | Path, manager=None):
        super().__init__(
            parent,
            "Live Tor log",
            "fa6s.file-lines",
            desktop_palette(CONFIG["mode"]).accent,
            width=680,
        )
        self.path = Path(path)
        self.manager = manager
        self.max_visible_lines = DEFAULT_MAX_VISIBLE_LINES
        self._visible_lines: list[tuple[int, str]] = []
        self._stream_offset = 0
        self._older_offset = 0
        self._pending_bytes = b""
        self._pending_start_offset = 0
        self._paused = False
        self._loading_older = False
        self._file_size = 0
        self._stream_anchor = b""
        self._read_busy = False
        self._active_action: str | None = None
        self._read_worker = None
        self._queued_read = None
        self._closing = False
        self._read_pool = QThreadPool(self)
        self._read_pool.setMaxThreadCount(1)

        # _FramelessDialog provides the shared custom title bar and message styling.
        self.setMinimumSize(760, 480)
        self.setMaximumSize(1600, 1100)
        self.resize(1080, 720)
        self._remember_preferred_size()

        intro = QLabel(
            "This window reads the active Tor log file directly. New lines appear automatically; "
            "older pages can be loaded without expanding the live buffer indefinitely.",
            self.body_host,
        )
        intro.setObjectName("dialogMessage")
        intro.setWordWrap(True)
        self.body_layout.addWidget(intro)

        self.path_label = QLabel(str(self.path), self.body_host)
        self.path_label.setObjectName("torLogPath")
        self.path_label.setWordWrap(True)
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body_layout.addWidget(self.path_label)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.load_older_button = QPushButton("Load older (500)", self.body_host)
        self.load_older_button.setObjectName("torLogAction")
        self.load_older_button.clicked.connect(self.load_older)
        toolbar.addWidget(self.load_older_button)

        self.latest_button = QPushButton("Jump to latest", self.body_host)
        self.latest_button.setObjectName("torLogAction")
        self.latest_button.clicked.connect(self.jump_to_latest)
        toolbar.addWidget(self.latest_button)

        self.stream_button = QPushButton("Pause stream", self.body_host)
        self.stream_button.setObjectName("torLogAction")
        self.stream_button.clicked.connect(self.toggle_stream)
        toolbar.addWidget(self.stream_button)

        toolbar.addStretch(1)
        self.limit_label = QLabel("Visible line limit", self.body_host)
        self.limit_label.setObjectName("torLogMuted")
        toolbar.addWidget(self.limit_label)
        self.limit_combo = QComboBox(self.body_host)
        self.limit_combo.setObjectName("torLogLimit")
        for amount in AVAILABLE_LINE_LIMITS:
            self.limit_combo.addItem(f"{amount:,}", amount)
        self.limit_combo.setCurrentIndex(AVAILABLE_LINE_LIMITS.index(self.max_visible_lines))
        self.limit_combo.currentIndexChanged.connect(self._line_limit_changed)
        toolbar.addWidget(self.limit_combo)
        self.body_layout.addLayout(toolbar)

        self.log_view = QTextEdit(self.body_host)
        self.log_view.setObjectName("torLogText")
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        # Force a left-to-right scrollbar/text layout even when the parent app or OS uses RTL.
        self.log_view.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.log_view.setPlaceholderText("Waiting for Tor to create tor.log…")
        self.log_view.setUndoRedoEnabled(False)
        self.body_layout.addWidget(self.log_view, 1)

        self.status_label = QLabel("Opening log file…", self.body_host)
        self.status_label.setObjectName("torLogMuted")
        self.status_label.setWordWrap(True)
        self.body_layout.addWidget(self.status_label)

        self.add_footer_spacer()
        self.clear_button = self.add_button(
            "Clear log history…", primary=False, callback=self.clear_log_history
        )
        self.clear_button.setIcon(qta.icon("fa6s.trash-can", color=self._colors["text"]))
        self.close_button = self.add_button("Close", primary=True, callback=self.accept)

        # Give the log viewport its own quiet surface in both themes. A
        # permanently dark editor inside the light dialog looked like a foreign
        # panel, even though the individual log severity colors were already themed.
        log_background = self._colors["panel"]
        self.setStyleSheet(self.styleSheet() + f"""
            QLabel#torLogPath {{
                color: {self._colors["muted"]}; background: {self._colors["panel"]};
                border: 1px solid {self._colors["border"]}; border-radius: 7px;
                padding: 8px; font-family: Consolas, 'Cascadia Mono', monospace; font-size: 8pt;
            }}
            QLabel#torLogMuted {{
                color: {self._colors["muted"]}; background: transparent; font-size: 8pt;
            }}
            QComboBox#torLogLimit {{
                color: {self._colors["text"]}; background: {self._colors["panel"]};
                border: 1px solid {self._colors["border"]}; border-radius: 7px;
                padding: 5px 8px; min-height: 25px;
            }}
            QPushButton#torLogAction {{
                color: {self._colors["text"]}; background: {self._colors["panel"]};
                border: 1px solid {self._colors["border"]}; border-radius: 7px;
                padding: 5px 9px; min-height: 28px; font-weight: 600;
            }}
            QPushButton#torLogAction:hover {{
                background: {self._colors["hover"]}; border-color: {self._accent};
            }}
            QPushButton#torLogAction:disabled {{
                color: {self._colors["muted"]}; background: transparent;
            }}
            QTextEdit#torLogText {{
                color: {self._colors["text"]}; background: {log_background};
                border: 1px solid {self._colors["border"]}; border-radius: 9px;
                padding: 8px; font-family: Consolas, 'Cascadia Mono', monospace; font-size: 9pt;
                selection-background-color: {self._accent};
            }}
        """)

        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._poll_file)
        self.apply_theme(CONFIG["mode"])
        self._initialize_tail()

    def apply_theme(self, mode: str) -> None:
        """Update the dialog shell, Tor severity colors and inline tokens together."""
        normalized = str(mode or "").strip().lower()
        if normalized not in {"dark", "light"}:
            return

        palette = desktop_palette(normalized)
        super().apply_theme(normalized, accent=palette.accent)
        self.clear_button.setIcon(qta.icon("fa6s.trash-can", color=palette.text))
        # QTextCharFormats store literal colors, so updating the stylesheet alone
        # would leave already-rendered lines in the previous theme. Recolor blocks
        # in place to preserve the reader's exact scroll position and avoid a full
        # document rebuild during a desktop appearance change.
        self._recolor_existing_lines()

    def _recolor_existing_lines(self) -> None:
        document = self.log_view.document()
        block = document.begin()
        while block.isValid():
            text = block.text()
            if text:
                cursor = QTextCursor(block)
                cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
                cursor.mergeCharFormat(self._format_for_line(text))
                apply_log_token_highlighting(
                    document,
                    block.position(),
                    text,
                    self._token_palette(),
                )
            block = block.next()

    def _initialize_tail(self):
        """Schedule the initial tail read; never scan a Tor log on the GUI thread."""
        set_localized_text(self.status_label, "Opening log file in the background…")
        self._queue_read("initial", read_log_snapshot, self.path, INITIAL_TAIL_LINES)
        self._timer.start()

    def _queue_read(self, action: str, function, *args) -> None:
        if self._closing:
            return
        if self._read_busy:
            queued_action = self._queued_read[0] if self._queued_read is not None else None
            # A confirmed Clear request disables its button until completion.
            # Do not let a later navigation click silently replace that action.
            if queued_action == "clear":
                return
            if action == "clear" or action != "poll":
                self._queued_read = (action, function, args)
            return
        worker = _LogReadWorker(action, function, *args)
        worker.signals.finished.connect(self._on_read_finished)
        worker.signals.failed.connect(self._on_read_failed)
        self._read_busy = True
        self._active_action = action
        self._read_worker = worker
        self._update_pagination_state()
        self._read_pool.start(worker)

    def _run_queued_read(self) -> None:
        if self._closing or self._read_busy or self._queued_read is None:
            return
        action, function, args = self._queued_read
        self._queued_read = None
        self._queue_read(action, function, *args)

    def _on_read_failed(self, action: str, error: str) -> None:
        self._read_busy = False
        self._active_action = None
        self._read_worker = None
        if action == "older":
            self._loading_older = False
        if action == "clear":
            self.clear_button.setEnabled(True)
        if not self._closing:
            set_localized_text(self.status_label, f"Could not read the Tor log: {error}")
            self._update_pagination_state()
            self._run_queued_read()

    def _on_read_finished(self, action: str, result) -> None:
        self._read_busy = False
        self._active_action = None
        self._read_worker = None
        if self._closing:
            return

        if action in {"initial", "latest"}:
            lines, older_offset, stream_offset, stream_anchor = result
            self._visible_lines = list(lines)
            self._older_offset = int(older_offset)
            self._stream_offset = int(stream_offset)
            self._stream_anchor = bytes(stream_anchor or b"")
            self._pending_bytes = b""
            self._pending_start_offset = self._stream_offset
            self._file_size = int(result[2])
            self._trim_visible()
            self._render_all(scroll_to_end=True)
            if self._file_size == 0:
                set_localized_text(self.status_label, "Waiting for Tor to create the log file.")
            else:
                self._update_status()
        elif action == "poll":
            self._apply_poll_result(result)
        elif action == "older":
            self._apply_older_page(result)
        elif action == "clear":
            self._visible_lines.clear()
            self._pending_bytes = b""
            self._pending_start_offset = 0
            self._stream_anchor = b""
            self._file_size = max(0, int(result or 0))
            self._stream_offset = self._file_size
            self._older_offset = 0
            self._render_all(vertical_value=0, horizontal_value=0)
            self._update_status("Tor log history cleared · streaming")
        self._update_pagination_state()
        if action == "clear":
            self.clear_button.setEnabled(True)
        self._run_queued_read()

    def _apply_poll_result(self, result: dict) -> None:
        if not isinstance(result, dict):
            return
        if result.get("missing"):
            self._file_size = 0
            self._stream_anchor = b""
            set_localized_text(self.status_label, "Waiting for Tor to create the log file.")
            return

        self._file_size = max(0, int(result.get("file_size", 0) or 0))
        self._stream_offset = max(0, int(result.get("stream_offset", self._stream_offset) or 0))
        self._pending_bytes = bytes(result.get("pending_bytes", b"") or b"")
        self._pending_start_offset = max(
            0, int(result.get("pending_start_offset", self._pending_start_offset) or 0)
        )
        self._stream_anchor = bytes(result.get("stream_anchor", self._stream_anchor) or b"")
        new_lines = list(result.get("new_lines", []) or [])
        if result.get("truncated"):
            self._visible_lines = new_lines
            self._older_offset = max(0, int(result.get("older_offset", 0) or 0))
            self._trim_visible()
            # A compacted file contains the newest retained history. Show that
            # tail immediately rather than replaying old bytes or preserving a
            # scroll position from the previous file generation.
            self._render_all(scroll_to_end=True)
            self._update_status()
            return
        if not new_lines:
            self._update_status()
            return

        vertical = self.log_view.verticalScrollBar()
        horizontal = self.log_view.horizontalScrollBar()
        old_vertical = vertical.value()
        old_horizontal = horizontal.value()
        old_maximum = vertical.maximum()
        was_at_bottom = old_vertical >= old_maximum - 2

        self._visible_lines.extend(new_lines)
        removed_lines = max(0, len(self._visible_lines) - self.max_visible_lines)
        if removed_lines:
            del self._visible_lines[:removed_lines]
            if self._visible_lines:
                self._older_offset = self._visible_lines[0][0]
        for _line_offset, text in new_lines:
            self._append_line_widget(text)
        if removed_lines:
            self._remove_first_document_lines(removed_lines)
        line_height = max(1, self.log_view.fontMetrics().lineSpacing())
        preserved_vertical = max(0, old_vertical - removed_lines * line_height)
        self._restore_scroll_position(
            preserved_vertical,
            old_horizontal,
            follow_bottom=was_at_bottom,
        )
        self._update_status()

    def _apply_older_page(self, result) -> None:
        older, start_offset = result
        self._loading_older = False
        if not older:
            self._older_offset = 0
            self._update_pagination_state()
            set_localized_text(self.status_label, "No older log entries are available.")
            return
        scrollbar = self.log_view.verticalScrollBar()
        horizontal = self.log_view.horizontalScrollBar()
        old_value = scrollbar.value()
        old_maximum = scrollbar.maximum()
        old_horizontal = horizontal.value()
        self._visible_lines = list(older) + self._visible_lines
        self._older_offset = int(start_offset)
        self._trim_visible()
        self._render_all(restore_scroll=False)

        def preserve_reading_position():
            new_scrollbar = self.log_view.verticalScrollBar()
            new_scrollbar.setValue(
                min(old_value + (new_scrollbar.maximum() - old_maximum), new_scrollbar.maximum())
            )
            self.log_view.horizontalScrollBar().setValue(
                min(old_horizontal, self.log_view.horizontalScrollBar().maximum())
            )

        QTimer.singleShot(0, preserve_reading_position)
        self._update_status("Loaded older entries · streaming")

    @staticmethod
    def _severity(text: str) -> str:
        match = re.search(r"\[(DEBUG|INFO|NOTICE|WARN(?:ING)?|ERR(?:OR)?|CRITICAL|FATAL)\]", text, re.I)
        if match:
            level = match.group(1).lower()
            if level in {"warn", "warning"}:
                return "warning"
            if level in {"err", "error"}:
                return "error"
            if level in {"critical", "fatal"}:
                return "critical"
            if level == "debug":
                return "debug"
            return "info"
        lowered = text.lower()
        if any(word in lowered for word in ("fatal", "critical")):
            return "critical"
        if any(word in lowered for word in ("error", "failed", "failure", "exception", "could not")):
            return "error"
        if any(word in lowered for word in ("warning", "retry", "rate limit")):
            return "warning"
        if "bootstrapped 100%" in lowered or "successfully" in lowered:
            return "success"
        if "bootstrapped" in lowered or "bootstrap" in lowered:
            return "info"
        return "debug" if "[debug]" in lowered else "info"

    def _format_for_line(self, text: str) -> QTextCharFormat:
        palette = {
            "debug": "#8793a3" if self._dark else "#778395",
            "info": "#d6e1ed" if self._dark else "#344357",
            "success": "#5bd49a" if self._dark else "#16824b",
            "warning": "#ffc857" if self._dark else "#a56600",
            "error": "#ff7b82" if self._dark else "#c62833",
            "critical": "#ff4d5a" if self._dark else "#a50f1b",
        }
        category = self._severity(text)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(palette[category]))
        fmt.setProperty(QTextFormat.Property.UserProperty, category)
        if category in {"success", "warning", "error", "critical"}:
            fmt.setFontWeight(700 if category != "warning" else 600)
        return fmt

    def _token_palette(self) -> dict[str, str]:
        return {
            "debug": "#8793a3" if self._dark else "#778395",
            "info": "#d6e1ed" if self._dark else "#344357",
            "success": "#5bd49a" if self._dark else "#16824b",
            "warning": "#ffc857" if self._dark else "#a56600",
            "error": "#ff7b82" if self._dark else "#c62833",
            "critical": "#ff4d5a" if self._dark else "#a50f1b",
            "muted": self._colors["muted"],
            "accent": self._accent,
        }

    def _restore_scroll_position(
        self,
        vertical_value: int,
        horizontal_value: int,
        *,
        follow_bottom: bool = False,
    ):
        """Restore the reader's viewport only after Qt has laid out inserted blocks."""
        def restore():
            vertical = self.log_view.verticalScrollBar()
            horizontal = self.log_view.horizontalScrollBar()
            vertical.setValue(vertical.maximum() if follow_bottom else min(vertical_value, vertical.maximum()))
            horizontal.setValue(min(horizontal_value, horizontal.maximum()))

        QTimer.singleShot(0, restore)

    def _append_line_widget(self, text: str):
        # Use a document cursor, not the QTextEdit's live cursor. setTextCursor()
        # at the end was moving both scroll bars every poll even if the user was
        # reading an older line in the middle of the file.
        cursor = QTextCursor(self.log_view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not cursor.atStart():
            cursor.insertBlock()
        line_start = cursor.position()
        cursor.insertText(text, self._format_for_line(text))
        apply_log_token_highlighting(
            self.log_view.document(), line_start, text, self._token_palette()
        )

    def _render_all(
        self,
        *,
        vertical_value: int | None = None,
        horizontal_value: int | None = None,
        scroll_to_end: bool = False,
        restore_scroll: bool = True,
    ):
        if vertical_value is None:
            vertical_value = self.log_view.verticalScrollBar().value()
        if horizontal_value is None:
            horizontal_value = self.log_view.horizontalScrollBar().value()

        self.log_view.clear()
        cursor = QTextCursor(self.log_view.document())
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        for index, (_offset, text) in enumerate(self._visible_lines):
            if index:
                cursor.insertBlock()
            line_start = cursor.position()
            cursor.insertText(text, self._format_for_line(text))
            apply_log_token_highlighting(
                self.log_view.document(), line_start, text, self._token_palette()
            )

        if restore_scroll:
            self._restore_scroll_position(
                vertical_value,
                horizontal_value,
                follow_bottom=scroll_to_end,
            )

    def _trim_visible(self):
        if len(self._visible_lines) <= self.max_visible_lines:
            self._update_pagination_state()
            return
        self._visible_lines = self._visible_lines[-self.max_visible_lines:]
        if self._visible_lines:
            self._older_offset = self._visible_lines[0][0]
        self._update_pagination_state()

    def _remove_first_document_lines(self, count: int):
        """Drop old QTextDocument blocks in place instead of rebuilding the whole viewer."""
        document = self.log_view.document()
        removable = min(max(0, int(count)), max(0, document.blockCount() - 1))
        for _ in range(removable):
            cursor = QTextCursor(document)
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()

    def _update_pagination_state(self):
        exhausted = self._older_offset <= 0
        full = len(self._visible_lines) >= self.max_visible_lines
        self.load_older_button.setEnabled(
            not exhausted and not full and not self._loading_older and not self._read_busy
        )
        set_localized_text(self.load_older_button, 
            "Maximum reached" if full else "No older lines" if exhausted else "Load older (500)"
        )

    def _update_status(self, prefix: str = "Streaming"):
        state = "paused" if self._paused else prefix
        set_localized_text(self.status_label,
            f"{state} · {len(self._visible_lines):,}/{self.max_visible_lines:,} lines visible · "
            f"{self._file_size:,} bytes in file"
        )
        self._update_pagination_state()

    def _poll_file(self):
        if self._paused or self._read_busy or self._closing:
            return
        self._queue_read(
            "poll",
            read_log_update,
            self.path,
            self._stream_offset,
            self._pending_bytes,
            self._pending_start_offset,
            self._file_size,
            self._stream_anchor,
        )

    def load_older(self):
        if self._loading_older or self._older_offset <= 0:
            return
        remaining = self.max_visible_lines - len(self._visible_lines)
        if remaining <= 0:
            self._update_pagination_state()
            return
        amount = min(PAGE_SIZE, remaining)
        self._loading_older = True
        self._queue_read("older", read_log_page_before, self.path, self._older_offset, amount)

    def jump_to_latest(self):
        self._queue_read("latest", read_log_snapshot, self.path, self.max_visible_lines)

    def toggle_stream(self):
        self._paused = not self._paused
        if self._paused:
            self._timer.stop()
            set_localized_text(self.stream_button, "Resume stream")
            set_localized_text(self.status_label, "Paused · new file data will be read when streaming resumes.")
        else:
            self._timer.start()
            set_localized_text(self.stream_button, "Pause stream")
            self._poll_file()
            self._update_status()

    def _line_limit_changed(self, _index: int):
        value = self.limit_combo.currentData()
        if type(value) is not int or value not in AVAILABLE_LINE_LIMITS:
            return
        self.max_visible_lines = value
        self._trim_visible()
        self._render_all()
        self._update_status()

    def clear_log_history(self):
        answer = QMessageBox.question(
            self,
            "Clear Tor log history",
            "Clear the contents of the current tor.log file? This removes the previous on-disk Tor log entries. "
            "New entries will continue to stream into this window while Tor is running.",
            buttons=QMessageBox.Yes | QMessageBox.No,
            defaultButton=QMessageBox.No,
        )
        if answer != StandardButton.Yes:
            return

        self.clear_button.setEnabled(False)
        self._queue_read("clear", _clear_tor_log_file, self.path, self.manager)

    def done(self, result: int):
        self._closing = True
        self._queued_read = None
        if hasattr(self, "_timer"):
            self._timer.stop()
        super().done(result)
