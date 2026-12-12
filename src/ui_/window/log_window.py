"""Theme-aware embedded event-log drawer for Home."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QTextEdit,
    QLabel,
    QSizePolicy,
)
import re

import qtawesome as qta

from ui_.window.design import desktop_palette
from ui_.window.log_highlighting import apply_log_token_highlighting
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPalette,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)


class LogWindow(QWidget):
    """A compact left-side pane; ProxyWindow animates its maximum width."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_ = parent
        # Home can receive queued events before its first theme pass completes.
        # Keep the token palette usable from the very first append; apply_theme()
        # replaces this default with the configured light/dark mode immediately
        # during normal application startup.
        self._dark_mode = True
        self.setObjectName("logsDrawer")
        self.setProperty("overlay", "false")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._overlay_surface_color = "#263342"
        self._overlay_border_color = "#607b99"
        self._overlay_accent_color = "#47a3f2"
        self.setMinimumWidth(0)
        self.setMinimumHeight(0)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 14, 12, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()

        title = QLabel("EVENT LOG")
        title.setObjectName("logTitle")
        header.addWidget(title)
        header.addStretch(1)

        self.btn_open_tor_log = QPushButton(qta.icon("fa6s.file-lines"), "Tor log")
        self.btn_open_tor_log.setObjectName("logIconButton")
        self.btn_open_tor_log.setToolTip("Open the live Tor log file")
        self.btn_open_tor_log.setAccessibleName("Open live Tor log file")
        self.btn_open_tor_log.setMinimumHeight(30)
        self.btn_open_tor_log.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        if self.parent_ is not None and hasattr(self.parent_, "open_tor_log_dialog"):
            self.btn_open_tor_log.clicked.connect(self.parent_.open_tor_log_dialog)
        else:
            self.btn_open_tor_log.setEnabled(False)
        header.addWidget(self.btn_open_tor_log)

        self.btn_clear = QPushButton(qta.icon("fa6s.trash"), "")
        self.btn_clear.setObjectName("logIconButton")
        self.btn_clear.setToolTip("Clear the visible event list (does not clear tor.log)")
        self.btn_clear.setFixedSize(30, 30)
        self.btn_clear.clicked.connect(self._clear_logs)
        header.addWidget(self.btn_clear)

        self.btn_close = QPushButton(qta.icon("fa6s.xmark"), "")
        self.btn_close.setObjectName("logIconButton")
        self.btn_close.setToolTip("Close event log")
        self.btn_close.setFixedSize(30, 30)
        if self.parent_ is not None and hasattr(self.parent_, "show_logs"):
            self.btn_close.clicked.connect(self.parent_.show_logs)
        else:
            self.btn_close.setEnabled(False)
        header.addWidget(self.btn_close)
        layout.addLayout(header)

        subtitle = QLabel("Live Tor and proxy events")
        subtitle.setObjectName("logSubtitle")
        layout.addWidget(subtitle)

        self.text_edit = QTextEdit(self)
        self.text_edit.setObjectName("logText")
        self.text_edit.setReadOnly(True)
        self.text_edit.document().setMaximumBlockCount(2000)
        self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.text_edit.setPlaceholderText("Events will appear here when TorProxy is active.")
        layout.addWidget(self.text_edit, 1)

    def paintEvent(self, event) -> None:
        if self.property("overlay") != "true":
            super().paintEvent(event)
            return

        # Paint the floating drawer as a genuinely opaque surface. Relying on
        # the stylesheet alone allowed some platform styles to leave the
        # QWidget background transparent, exposing Home controls underneath.
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = min(18.0, rect.height() / 8.0)
        right = rect.right()
        path = QPainterPath()
        path.moveTo(rect.left(), rect.top())
        path.lineTo(right - radius, rect.top())
        path.quadTo(right, rect.top(), right, rect.top() + radius)
        path.lineTo(right, rect.bottom() - radius)
        path.quadTo(right, rect.bottom(), right - radius, rect.bottom())
        path.lineTo(rect.left(), rect.bottom())
        path.closeSubpath()

        painter.setPen(Qt.PenStyle.NoPen)
        painter.fillPath(path, QColor(self._overlay_surface_color))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(self._overlay_border_color), 1.0))
        painter.drawPath(path)
        painter.setPen(QPen(QColor(self._overlay_accent_color), 2.0))
        painter.drawLine(
            QPointF(right - 1.0, rect.top() + radius),
            QPointF(right - 1.0, rect.bottom() - radius),
        )
        painter.end()

    def _clear_logs(self):
        self.text_edit.clear()

    def set_overlay_mode(self, enabled: bool) -> None:
        """Give the floating drawer a distinct surface without changing log contents."""
        value = "true" if enabled else "false"
        if self.property("overlay") == value:
            return
        self.setProperty("overlay", value)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def apply_theme(self, mode):
        self._dark_mode = mode == "dark"
        p = desktop_palette(mode)
        surface, border, text, muted, editor = p.header, p.border, p.text, p.muted, p.field
        overlay_surface, overlay_border, accent = p.surface, p.border, p.accent
        self._overlay_surface_color = overlay_surface
        self._overlay_border_color = overlay_border
        self._overlay_accent_color = accent
        self.setStyleSheet(f"""
            QWidget#logsDrawer {{
                background: {surface}; border-right: 1px solid {border};
                border-radius: 0;
            }}
            QWidget#logsDrawer[overlay="true"] {{
                background: transparent;
                border: none;
                border-radius: 0;
            }}
            QLabel#logTitle {{ background: transparent; color: {text}; font-size: 11px; font-weight: 800; letter-spacing: 1px; }}
            QLabel#logSubtitle {{ background: transparent; color: {muted}; font-size: 10px; }}
            QTextEdit#logText {{ background: {editor}; color: {text}; border: 1px solid {border}; border-radius: 8px; padding: 8px; font-family: Consolas, 'Cascadia Mono', monospace; font-size: 10px; }}
            QPushButton#logIconButton {{ background: transparent; border: 1px solid {border}; border-radius: 7px; }}
            QPushButton#logIconButton:hover {{ background: {p.hover}; border-color: {accent}; }}
        """)
        self.btn_open_tor_log.setIcon(qta.icon("fa6s.file-lines", color=text))
        self.btn_clear.setIcon(qta.icon("fa6s.trash", color=text))
        self.btn_close.setIcon(qta.icon("fa6s.xmark", color=text))

        # Keep the native QTextEdit palette synchronized as well as its QSS.
        # Individual lines carry QTextCharFormats, so _recolor_existing_logs()
        # below must update those stored foregrounds after every theme change.
        editor_palette = self.text_edit.palette()
        editor_palette.setColor(QPalette.ColorRole.Base, QColor(editor))
        editor_palette.setColor(QPalette.ColorRole.Window, QColor(editor))
        editor_palette.setColor(QPalette.ColorRole.Text, QColor(text))
        editor_palette.setColor(QPalette.ColorRole.WindowText, QColor(text))
        editor_palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(muted))
        editor_palette.setColor(QPalette.ColorRole.Highlight, QColor(accent))
        editor_palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        self.text_edit.setPalette(editor_palette)
        viewport = self.text_edit.viewport()
        viewport.setPalette(editor_palette)
        self._recolor_existing_logs()

        # In overlay mode the drawer background is painted manually from cached
        # palette colors, while QTextEdit paints its document through a viewport.
        # Explicit updates keep both surfaces in sync immediately after a switch.
        viewport.update()
        self.text_edit.update()
        self.update()

    @staticmethod
    def _message_level(message, level=None):
        """Prefer an explicit logger level, then classify common Tor event prefixes."""
        if level is not None:
            if isinstance(level, int):
                if level >= 50:
                    return "critical"
                if level >= 40:
                    return "error"
                if level >= 30:
                    return "warning"
                if level <= 10:
                    return "debug"
                if level >= 20:
                    return "info"
            normalized = str(level).strip().lower()
            if normalized in {"critical", "fatal"}:
                return "critical"
            if normalized in {"error", "exception"}:
                return "error"
            if normalized in {"warning", "warn"}:
                return "warning"
            if normalized == "debug":
                return "debug"
            if normalized == "success":
                return "success"
            if normalized == "info":
                return "info"

        text = str(message).strip()
        prefix = re.match(
            r"^\s*\[?(DEBUG|INFO|NOTICE|WARN(?:ING)?|ERR(?:OR)?|CRITICAL|FATAL)\]?(?=\s|:|$)",
            text,
            re.I,
        )
        if prefix is None:
            without_tag = re.sub(r"^\s*\[[^]]+\]\s*", "", text)
            prefix = re.match(
                r"^(DEBUG|INFO|NOTICE|WARN(?:ING)?|ERR(?:OR)?|CRITICAL|FATAL)\b",
                without_tag,
                re.I,
            )
        if prefix:
            token = prefix.group(1).lower()
            if token in {"err", "error"}:
                return "error"
            if token in {"warn", "warning"}:
                return "warning"
            if token in {"critical", "fatal"}:
                return "critical"
            if token == "debug":
                return "debug"
            return "info"

        lowered = text.lower()
        if re.search(r"\b(critical|fatal)\b", lowered):
            return "critical"
        if re.search(r"\b(error|err|failed|failure|exception|traceback)\b", lowered) or "could not" in lowered:
            return "error"
        if re.search(r"\b(warning|warn|retrying|retry|rate-limit|rate limit)\b", lowered) or any(
            token in lowered for token in ("not accepted", "not ready")
        ):
            return "warning"
        if any(token in lowered for token in (
            "connected", "connection established", "bootstrap completed", "started successfully",
            "restored.", "proxy enabled", "tor accepted", "successfully"
        )):
            return "success"
        if any(token in lowered for token in ("debug:", "debug ")):
            return "debug"
        return "info"

    def update_log(self, message, level=None):
        """Append plain text with a severity color, without interpreting log text as HTML."""
        text = str(message)
        category = self._message_level(text, level)
        fmt = self._format_for_category(category)

        # Follow new events only when the reader is already at (or very close
        # to) the tail. Keep the current viewport position when they scroll up.
        scroll_bar = self.text_edit.verticalScrollBar()
        previous_scroll_value = scroll_bar.value()
        distance_from_bottom = scroll_bar.maximum() - previous_scroll_value
        follow_tail = distance_from_bottom <= max(2, scroll_bar.singleStep() * 2)

        # Use a document cursor instead of moving QTextEdit's visible cursor to
        # the end; setTextCursor()/ensureCursorVisible() would pull readers away
        # from older entries even when they had intentionally scrolled upward.
        cursor = QTextCursor(self.text_edit.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not cursor.atStart():
            cursor.insertBlock()
        line_start = cursor.position()
        cursor.insertText(text, fmt)
        apply_log_token_highlighting(
            self.text_edit.document(), line_start, text, self._token_palette()
        )

        if follow_tail:
            scroll_bar.setValue(scroll_bar.maximum())
        else:
            scroll_bar.setValue(min(previous_scroll_value, scroll_bar.maximum()))

    def _format_for_category(self, category):
        color = self._log_palette().get(category, self._log_palette()["info"])
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        fmt.setProperty(QTextFormat.Property.UserProperty, category)
        if category in {"error", "critical", "warning", "success"}:
            fmt.setFontWeight(700 if category != "warning" else 600)
        return fmt

    def _recolor_existing_logs(self):
        """Reapply severity colors after light/dark theme changes."""
        block = self.text_edit.document().begin()
        while block.isValid():
            text = block.text()
            if text:
                probe = QTextCursor(block)
                probe.movePosition(QTextCursor.MoveOperation.NextCharacter)
                stored_level = probe.charFormat().property(QTextFormat.Property.UserProperty)
                if not isinstance(stored_level, str) or stored_level not in {
                    "debug", "info", "success", "warning", "error", "critical"
                }:
                    stored_level = self._message_level(text)
                cursor = QTextCursor(block)
                cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
                cursor.mergeCharFormat(self._format_for_category(stored_level))
                apply_log_token_highlighting(
                    self.text_edit.document(),
                    block.position(),
                    text,
                    self._token_palette(),
                )
            block = block.next()

    def _token_palette(self):
        palette = self._log_palette()
        theme = desktop_palette("dark" if self._dark_mode else "light")
        palette.update({"muted": theme.muted, "accent": theme.accent})
        return palette

    def _log_palette(self):
        """Use the active desktop palette for every Event Log severity."""
        mode = "dark" if getattr(self, "_dark_mode", True) else "light"
        palette = desktop_palette(mode)
        return {
            "debug": palette.muted,
            "info": palette.text,
            "success": palette.success,
            "warning": palette.warning,
            "error": palette.danger,
            "critical": palette.danger,
        }
