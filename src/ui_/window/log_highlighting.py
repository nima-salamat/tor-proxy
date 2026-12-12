"""Inline syntax highlighting shared by the Event Log and Tor log viewers."""
from __future__ import annotations

import re

from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor, QTextDocument


_TIMESTAMP = re.compile(
    r"^\s*\[?(?:"
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
    r"|[A-Za-z]{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?"
    r")\]?"
)
_LEVEL = re.compile(
    r"\[(DEBUG|INFO|NOTICE|WARN(?:ING)?|ERR(?:OR)?|CRITICAL|FATAL)\]", re.I
)
_BOOTSTRAP = re.compile(r"\bBootstrapped\s+(\d{1,3})%", re.I)
_ENDPOINT = re.compile(
    r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?(?![\w.])"
    r"|\b(?:localhost|[A-Za-z0-9][A-Za-z0-9.-]*\.onion):\d{1,5}\b"
    r"|\[(?:[0-9a-f]{0,4}:){2,}[0-9a-f:]+\](?::\d{1,5})?",
    re.I,
)
_KEY_VALUE = re.compile(
    r'\b(PROGRESS|TAG|SUMMARY|REASON|STATUS|PID|PORT|SOCKS(?:PORT)?|'
    r'CONTROL(?:PORT)?|DNS(?:PORT)?)=(".*?"|\'.*?\'|[^\s,;]+)',
    re.I,
)
_MODULE = re.compile(
    r"\[(CIRC|ORCONN|SOCKS|DIR|NET|GENERAL|CONFIG|BUG|HEARTBEAT)\]", re.I
)
_TECHNICAL = re.compile(
    r"\b(SOCKS5?|HTTP CONNECT|ControlPort|DNSPort|SocksPort|Bridge|"
    r"Bootstrap|Circuit|ORCONN|Tor|proxy|tunnel)\b",
    re.I,
)
_SUCCESS_WORD = re.compile(
    r"\b(listening|connected|established|started|ready|completed|"
    r"success(?:fully)?|done)\b",
    re.I,
)
_WARNING_WORD = re.compile(r"\b(retrying|retry|degraded|stopping|timeout)\b", re.I)
_ERROR_WORD = re.compile(
    r"\b(failed|failure|exception|denied|rejected|fatal|critical)\b", re.I
)


def _qt_offset(text: str, index: int) -> int:
    """Convert a Python character index to QTextDocument's UTF-16 position."""
    return len(text[:index].encode("utf-16-le")) // 2


def collect_log_token_spans(
    text: str,
) -> tuple[tuple[int, int, str, bool, bool], ...]:
    """Parse one log line into cached UTF-16 ranges and semantic color roles.

    The returned ranges are independent of the active palette. Callers can
    therefore recolor a large log document without rerunning the regular
    expressions or repeatedly converting Python offsets during every theme
    switch.
    """
    matches: list[tuple[int, int, int, str, bool, bool]] = []

    def add(
        start: int,
        end: int,
        key: str,
        priority: int,
        *,
        bold: bool = False,
        italic: bool = False,
    ) -> None:
        if start >= end:
            return
        matches.append((priority, start, end, key, bold, italic))

    timestamp = _TIMESTAMP.match(text)
    if timestamp:
        add(timestamp.start(), timestamp.end(), "muted", 110, italic=True)

    for match in _LEVEL.finditer(text):
        level = match.group(1).lower()
        key = (
            "warning" if level in {"warn", "warning"}
            else "error" if level in {"err", "error"}
            else "critical" if level in {"critical", "fatal"}
            else "debug" if level == "debug"
            else "info"
        )
        add(match.start(), match.end(), key, 105, bold=True)

    for match in _BOOTSTRAP.finditer(text):
        value = int(match.group(1))
        add(
            match.start(1),
            match.end(1) + 1,
            "success" if value >= 100 else "accent",
            100,
            bold=True,
        )

    for match in _KEY_VALUE.finditer(text):
        add(match.start(1), match.end(1), "muted", 95, bold=True)
        add(match.start(2), match.end(2), "accent", 94)

    for match in _ENDPOINT.finditer(text):
        add(match.start(), match.end(), "accent", 90, bold=True)

    for match in _MODULE.finditer(text):
        add(match.start(), match.end(), "accent", 85, bold=True)

    for pattern, key, priority in (
        (_ERROR_WORD, "error", 80),
        (_WARNING_WORD, "warning", 75),
        (_SUCCESS_WORD, "success", 70),
        (_TECHNICAL, "accent", 60),
    ):
        for match in pattern.finditer(text):
            add(match.start(), match.end(), key, priority, bold=True)

    occupied = bytearray(len(text))
    spans = []
    for _priority, start, end, key, bold, italic in sorted(
        matches, key=lambda item: (-item[0], item[1], item[2])
    ):
        if any(occupied[start:end]):
            continue
        occupied[start:end] = b"\\x01" * (end - start)
        spans.append(
            (_qt_offset(text, start), _qt_offset(text, end), key, bold, italic)
        )
    return tuple(spans)


def apply_log_token_highlighting(
    document: QTextDocument,
    line_start: int,
    text: str,
    palette: dict[str, str],
) -> None:
    """Color timestamps, severity tags, Tor fields, endpoints and state tokens."""
    format_cache: dict[tuple[str, bool, bool], QTextCharFormat] = {}
    for start, end, key, bold, italic in collect_log_token_spans(text):
        cache_key = (key, bold, italic)
        char_format = format_cache.get(cache_key)
        if char_format is None:
            color = palette.get(key)
            if not color:
                continue
            char_format = QTextCharFormat()
            char_format.setForeground(QColor(color))
            if bold:
                char_format.setFontWeight(700)
            if italic:
                char_format.setFontItalic(True)
            format_cache[cache_key] = char_format

        cursor = QTextCursor(document)
        cursor.setPosition(line_start + start)
        cursor.setPosition(
            line_start + end,
            QTextCursor.MoveMode.KeepAnchor,
        )
        cursor.mergeCharFormat(char_format)
