"""Theme-aware embedded event-log drawer for Home."""
from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QTextEdit,
    QLabel,
    QSizePolicy,
)
import logging
import re
import time

import qtawesome as qta

from ui_.window.design import desktop_palette, desktop_theme_overrides, visual_theme_key
from ui_.window.log_highlighting import collect_log_token_spans
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPalette,
    QTextBlockUserData,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)


logger = logging.getLogger(__name__)


class _LogBlockStyle(QTextBlockUserData):
    """Theme-independent metadata cached alongside one Event Log paragraph."""

    def __init__(self, text: str, category: str, spans: tuple) -> None:
        super().__init__()
        self.text = text
        self.category = category
        self.spans = spans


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
        self._theme_signature = None
        self._theme_recolor_pending = False
        self._theme_recolor_cursor = None
        self._theme_recolor_format_cursor = None
        self._theme_recolor_timer = QTimer(self)
        self._theme_recolor_timer.setSingleShot(True)
        self._theme_recolor_timer.timeout.connect(self._recolor_existing_logs_chunk)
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
        self.btn_clear.setAccessibleName("Clear visible event log")
        self.btn_clear.setFixedSize(30, 30)
        self.btn_clear.clicked.connect(self._clear_logs)
        header.addWidget(self.btn_clear)

        self.btn_close = QPushButton(qta.icon("fa6s.xmark"), "")
        self.btn_close.setObjectName("logIconButton")
        self.btn_close.setToolTip("Close event log")
        self.btn_close.setAccessibleName("Close event log")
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
        self._theme_recolor_timer.stop()
        self._theme_recolor_pending = False
        self._theme_recolor_cursor = None
        self._theme_recolor_format_cursor = None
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
        """Apply colors and reuse cached line semantics instead of reparsing log text."""
        signature = (str(mode), visual_theme_key())
        if self._theme_signature == signature:
            return False

        theme_started = time.perf_counter()
        self._dark_mode = mode == "dark"
        p = desktop_palette(mode)
        surface, border, text, muted, editor = p.header, p.border, p.text, p.muted, p.field
        overlay_surface, overlay_border, accent = p.surface, p.border, p.accent
        self._overlay_surface_color = overlay_surface
        self._overlay_border_color = overlay_border
        self._overlay_accent_color = accent

        stylesheet_started = time.perf_counter()
        log_stylesheet = f"""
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
        """
        self.setStyleSheet(
            log_stylesheet + "\n" + desktop_theme_overrides(mode)
        )
        self.btn_open_tor_log.setIcon(qta.icon("fa6s.file-lines", color=text))
        self.btn_clear.setIcon(qta.icon("fa6s.trash", color=text))
        self.btn_close.setIcon(qta.icon("fa6s.xmark", color=text))
        stylesheet_ms = (time.perf_counter() - stylesheet_started) * 1000.0

        palette_started = time.perf_counter()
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
        palette_ms = (time.perf_counter() - palette_started) * 1000.0

        recolor_started = time.perf_counter()
        self._start_incremental_recolor()
        recolor_queue_ms = (time.perf_counter() - recolor_started) * 1000.0

        # In overlay mode the drawer background is painted manually from cached
        # palette colors, while QTextEdit paints its document through a viewport.
        viewport.update()
        self.text_edit.update()
        self.update()
        self._theme_signature = signature

        total_ms = (time.perf_counter() - theme_started) * 1000.0
        logger.info(
            "Event Log theme queued in %.1f ms "
            "(stylesheet %.1f ms, palette %.1f ms, first recolor batch %.1f ms, "
            "%d blocks pending).",
            total_ms,
            stylesheet_ms,
            palette_ms,
            recolor_queue_ms,
            self.text_edit.document().blockCount(),
        )
        return True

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
        """Append a plain-text event and cache its semantic formatting once."""
        text = str(message)
        category = self._message_level(text, level)

        # Follow new events only when the reader is already at (or very close
        # to) the tail. Keep the current viewport position when they scroll up.
        scroll_bar = self.text_edit.verticalScrollBar()
        previous_scroll_value = scroll_bar.value()
        distance_from_bottom = scroll_bar.maximum() - previous_scroll_value
        follow_tail = distance_from_bottom <= max(2, scroll_bar.singleStep() * 2)

        # Keep the document cursor independent of the visible QTextEdit cursor.
        cursor = QTextCursor(self.text_edit.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not cursor.atStart():
            cursor.insertBlock()
        cursor.insertText(text, self._format_for_category(category))

        # Regex parsing and Python-to-Qt UTF-16 offset conversion happen once,
        # when this line arrives. Theme changes only replace the cached colors.
        block = cursor.block()
        style = _LogBlockStyle(text, category, collect_log_token_spans(text))
        block.setUserData(style)
        self._apply_cached_block_style(
            QTextCursor(self.text_edit.document()),
            block,
            style,
            category_formats={category: self._format_for_category(category)},
            token_formats={},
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

    def _format_for_token(self, role, bold, italic, palette):
        fmt = QTextCharFormat()
        color = palette.get(role)
        if color:
            fmt.setForeground(QColor(color))
        if bold:
            fmt.setFontWeight(700)
        if italic:
            fmt.setFontItalic(True)
        return fmt

    def _apply_cached_block_style(
        self,
        cursor,
        block,
        style,
        *,
        category_formats,
        token_formats,
        token_palette=None,
    ):
        """Apply one paragraph's cached roles using a reused QTextCursor."""
        category_format = category_formats.get(style.category)
        if category_format is None:
            category_format = self._format_for_category(style.category)
            category_formats[style.category] = category_format

        cursor.setPosition(block.position())
        cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
        cursor.mergeCharFormat(category_format)

        base_position = block.position()
        palette = token_palette if token_palette is not None else self._token_palette()
        for start, end, role, bold, italic in style.spans:
            key = (role, bold, italic)
            char_format = token_formats.get(key)
            if char_format is None:
                char_format = self._format_for_token(role, bold, italic, palette)
                token_formats[key] = char_format
            cursor.setPosition(base_position + start)
            cursor.setPosition(
                base_position + end,
                QTextCursor.MoveMode.KeepAnchor,
            )
            cursor.mergeCharFormat(char_format)

    def _start_incremental_recolor(self) -> None:
        """Recolor the first small batch now and yield between later batches."""
        self._theme_recolor_timer.stop()
        self._theme_recolor_pending = True
        self._theme_recolor_started = time.perf_counter()
        document = self.text_edit.document()
        self._theme_recolor_cursor = QTextCursor(document)
        self._theme_recolor_cursor.movePosition(QTextCursor.MoveOperation.Start)
        self._theme_recolor_format_cursor = QTextCursor(document)
        self._theme_recolor_category_formats = {}
        self._theme_recolor_token_formats = {}
        self._theme_recolor_token_palette = self._token_palette()
        self._theme_recolor_block_count = 0
        self._theme_recolor_token_span_count = 0
        self._recolor_existing_logs_chunk()

    def _recolor_existing_logs_chunk(self) -> None:
        """Update a bounded number of document blocks per GUI event-loop turn."""
        if not self._theme_recolor_pending:
            return

        document = self.text_edit.document()
        cursor = self._theme_recolor_cursor
        format_cursor = self._theme_recolor_format_cursor
        if cursor is None or format_cursor is None:
            self._finish_incremental_recolor()
            return

        block = cursor.block()
        if not block.isValid():
            self._finish_incremental_recolor()
            return

        processed = 0
        batch_limit = 64
        while block.isValid() and processed < batch_limit:
            text = block.text()
            if text:
                style = block.userData()
                if not isinstance(style, _LogBlockStyle) or style.text != text:
                    # Recover safely if a block was created outside update_log().
                    probe = QTextCursor(block)
                    probe.movePosition(QTextCursor.MoveOperation.NextCharacter)
                    stored_level = probe.charFormat().property(
                        QTextFormat.Property.UserProperty
                    )
                    if not isinstance(stored_level, str) or stored_level not in {
                        "debug", "info", "success", "warning", "error", "critical"
                    }:
                        stored_level = self._message_level(text)
                    style = _LogBlockStyle(
                        text,
                        stored_level,
                        collect_log_token_spans(text),
                    )
                    block.setUserData(style)

                self._apply_cached_block_style(
                    format_cursor,
                    block,
                    style,
                    category_formats=self._theme_recolor_category_formats,
                    token_formats=self._theme_recolor_token_formats,
                    token_palette=self._theme_recolor_token_palette,
                )
                self._theme_recolor_block_count += 1
                self._theme_recolor_token_span_count += len(style.spans)

            next_block = block.next()
            if not next_block.isValid():
                self._finish_incremental_recolor()
                return
            # Keep a QTextCursor as the iterator so document edits before the
            # current position adjust it safely while live events are appended.
            cursor.setPosition(next_block.position())
            block = next_block
            processed += 1

        if self._theme_recolor_pending:
            # A tiny delay gives pending input and paint events a chance to run.
            self._theme_recolor_timer.start(1)

    def _finish_incremental_recolor(self) -> None:
        if not self._theme_recolor_pending:
            return
        self._theme_recolor_pending = False
        self._theme_recolor_timer.stop()
        elapsed_ms = (time.perf_counter() - self._theme_recolor_started) * 1000.0
        self._theme_recolor_cursor = None
        self._theme_recolor_format_cursor = None
        self.text_edit.viewport().update()
        self.text_edit.update()
        logger.info(
            "Event Log cached recolor completed in %.1f ms (%d blocks, %d token spans).",
            elapsed_ms,
            self._theme_recolor_block_count,
            self._theme_recolor_token_span_count,
        )

    def _recolor_existing_logs(self):
        """Reapply cached severity/token roles without reparsing every line."""
        document = self.text_edit.document()
        block = document.begin()
        cursor = QTextCursor(document)
        category_formats = {}
        token_formats = {}
        token_palette = self._token_palette()
        block_count = 0
        token_span_count = 0

        while block.isValid():
            text = block.text()
            if text:
                style = block.userData()
                if not isinstance(style, _LogBlockStyle) or style.text != text:
                    # Recover safely if a block was created by an older caller
                    # or changed without going through update_log().
                    probe = QTextCursor(block)
                    probe.movePosition(QTextCursor.MoveOperation.NextCharacter)
                    stored_level = probe.charFormat().property(
                        QTextFormat.Property.UserProperty
                    )
                    if not isinstance(stored_level, str) or stored_level not in {
                        "debug", "info", "success", "warning", "error", "critical"
                    }:
                        stored_level = self._message_level(text)
                    style = _LogBlockStyle(
                        text,
                        stored_level,
                        collect_log_token_spans(text),
                    )
                    block.setUserData(style)

                self._apply_cached_block_style(
                    cursor,
                    block,
                    style,
                    category_formats=category_formats,
                    token_formats=token_formats,
                    token_palette=token_palette,
                )
                block_count += 1
                token_span_count += len(style.spans)
            block = block.next()

        return block_count, token_span_count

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
