"""Theme-aware checkbox indicators shared by all Settings pages."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QCheckBox, QStyle, QStyleOptionButton

from config import CONFIG
from ui_.window.design import DesktopPalette, desktop_palette


class ThemeAwareCheckBox(QCheckBox):
    """A standard accessible checkbox with an indicator painted from app tokens.

    QDarkStyle's bundled checkbox images are intentionally platform-neutral,
    but their fixed colors do not follow TorProxy's four visual themes. Keep
    Qt's normal checkbox layout, interaction and label painting, then replace
    only the indicator artwork with a small vector surface using the active
    desktop palette.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._theme_palette: DesktopPalette = desktop_palette(
            CONFIG.get("mode", "dark")
        )
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_theme_palette(self, palette: DesktopPalette) -> None:
        """Update indicator colors after the application changes its theme."""
        if self._theme_palette == palette:
            return
        self._theme_palette = palette
        self.update()

    def _indicator_rect(self):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        return self.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxIndicator, option, self
        )

    def paintEvent(self, event) -> None:
        option = QStyleOptionButton()
        self.initStyleOption(option)

        painter = QPainter(self)
        self.style().drawControl(
            QStyle.ControlElement.CE_CheckBox, option, painter, self
        )

        indicator = self._indicator_rect()
        if not indicator.isValid():
            return

        palette = self._theme_palette
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        checked = bool(option.state & QStyle.StateFlag.State_On)
        partially_checked = bool(option.state & QStyle.StateFlag.State_NoChange)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        pressed = bool(option.state & QStyle.StateFlag.State_Sunken)

        if checked or partially_checked:
            if enabled:
                fill = palette.primary_hover if hovered or pressed else palette.primary
                border = fill
                mark = "#ffffff"
            else:
                fill = palette.disabled
                border = palette.disabled
                mark = palette.canvas
        else:
            fill = palette.field
            border = palette.accent if hovered else palette.border
            mark = palette.text
            if hovered and enabled:
                fill = palette.hover
            if pressed and enabled:
                fill = palette.pressed
            if not enabled:
                fill = palette.canvas
                border = palette.border

        rect = QRectF(indicator).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = min(4.0, rect.width() / 4.0, rect.height() / 4.0)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(border), 1.0))
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(rect, radius, radius)

        if checked:
            path = QPainterPath()
            path.moveTo(
                rect.left() + rect.width() * 0.22,
                rect.top() + rect.height() * 0.53,
            )
            path.lineTo(
                rect.left() + rect.width() * 0.43,
                rect.top() + rect.height() * 0.72,
            )
            path.lineTo(
                rect.left() + rect.width() * 0.79,
                rect.top() + rect.height() * 0.30,
            )
            painter.setPen(
                QPen(
                    QColor(mark),
                    max(1.7, rect.width() * 0.13),
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        elif partially_checked:
            painter.setPen(
                QPen(
                    QColor(mark),
                    max(1.7, rect.height() * 0.13),
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            y = rect.center().y()
            painter.drawLine(
                QPointF(rect.left() + rect.width() * 0.25, y),
                QPointF(rect.right() - rect.width() * 0.25, y),
            )

        painter.restore()
