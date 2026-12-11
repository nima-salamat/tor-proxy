"""Reusable navigation buttons, status placeholders and page loading indicators."""
from __future__ import annotations

import math
import time

import qtawesome as qta
from PySide6.QtCore import (
    QPoint, QPointF, QRect, QRectF, QSize, QTimer, Qt, Signal,
    QEasingCurve, QVariantAnimation,
)
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter,
    QPainterPath, QPalette, QPen,
)
from PySide6.QtWidgets import (
    QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from config import CONFIG
from ui_.window.design import desktop_palette, visual_theme_key
from ui_.window.theme import system_animations_enabled
from ui_.widgets.chrome import _ReleaseSafeButton
from ui_.window.i18n import set_localized_text, translate_text


class GlassButtonSurface:
    """Shared high-quality glass capsule renderer for navigation buttons."""

    _NAVIGATION_WIDTH_DURATION_MS = 300

    def _init_glass_surface(self):
        self._glass_normal_top = QColor(67, 78, 96, 158)
        self._glass_normal_bottom = QColor(38, 48, 63, 122)
        self._glass_hover = QColor(105, 127, 154, 87)
        self._glass_selected = QColor(124, 151, 181, 107)
        self._glass_pressed = QColor(105, 127, 154, 125)
        self._glass_border = QColor(190, 204, 222, 77)
        self._glass_accent = QColor(180, 203, 231, 220)
        # Glass buttons paint their own capsule-shaped focus state. Prevent
        # the application-wide policy from adding a second rectangular ring.
        self.setProperty("buttonOwnsFocusRing", True)
        self._keyboard_focus = False
        self._hovered = False
        self._hover_expanded = False
        self._animated_width = None
        self._navigation_width_animation = QVariantAnimation(self)
        self._navigation_width_animation.setDuration(
            self._NAVIGATION_WIDTH_DURATION_MS
        )
        self._navigation_width_animation.setEasingCurve(
            QEasingCurve.Type.InOutCubic
        )
        self._navigation_width_animation.valueChanged.connect(
            self._set_animated_navigation_width
        )
        self._navigation_width_animation.finished.connect(
            self._finish_navigation_width_animation
        )
        self.toggled.connect(self._on_checked_changed)

    def _hover_size_hint(self, required_width):
        """Use an eased intermediate width while the selected page changes."""
        hint = super().sizeHint()
        if self._animated_width is not None:
            hint.setWidth(max(1, int(round(self._animated_width))))
        elif self._hover_expanded:
            hint.setWidth(max(hint.width(), int(required_width)))
        return hint

    def _set_animated_navigation_width(self, width):
        width = max(1, int(round(width)))
        if width == self._animated_width:
            return
        self._animated_width = width
        # Changing the size hint lets the parent HBoxLayout move every
        # neighbouring navigation item along with the same eased transition.
        self.updateGeometry()
        self.update()

    def _finish_navigation_width_animation(self):
        self._animated_width = None
        self.updateGeometry()
        self.update()

    def _sync_expanded_state(self):
        """Animate the active page width instead of abruptly reflowing the row."""
        expanded = bool(self.isChecked())
        if expanded == self._hover_expanded:
            return

        current_width = self._animated_width
        if current_width is None:
            current_width = self.width()
        if current_width <= 0:
            current_width = self.sizeHint().width()

        # A second page selection can happen before the prior transition ends.
        # Stop it and retarget from its current interpolated width, not from an
        # old endpoint, so rapid navigation never produces a width jump.
        self._navigation_width_animation.stop()
        self._hover_expanded = expanded
        self._animated_width = None
        target_width = max(1, int(self.sizeHint().width()))

        animate = (
            self.isVisible()
            and abs(int(current_width) - target_width) > 1
            and system_animations_enabled()
        )
        if animate:
            self._animated_width = max(1, int(current_width))
            self.updateGeometry()
            self._navigation_width_animation.setStartValue(
                self._animated_width
            )
            self._navigation_width_animation.setEndValue(target_width)
            self._navigation_width_animation.start()
        else:
            self.updateGeometry()

        self._notify_navigation_layout()
        self.update()

    def _on_checked_changed(self, _checked=False):
        self._sync_expanded_state()

    def _notify_navigation_layout(self):
        """Let the top bar adapt when the selected page changes its width."""
        parent = self.parentWidget()
        while parent is not None:
            refresh = getattr(parent, "refresh_responsive_layout", None)
            if callable(refresh):
                refresh()
                break
            parent = parent.parentWidget()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._hovered = True
        # Hover changes only the painted surface, not this button's geometry.
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._hovered = False
        self.update()

    def navigation_compact_width(self):
        """Return the normal style size without temporary hover expansion."""
        return super().sizeHint().width()

    def navigation_expanded_width(self):
        """Return the width needed to show the full icon/caption pair."""
        required_width = getattr(self, "_required_hover_width", None)
        if not callable(required_width):
            return self.navigation_compact_width()
        return max(self.navigation_compact_width(), int(required_width()))

    def _label_font(self):
        """Match the navigation stylesheet's normal and selected font weights."""
        font = QFont(self.font())
        font.setWeight(
            QFont.Weight.Bold if self.isChecked() else QFont.Weight.DemiBold
        )
        return font

    def setGlassPalette(
        self, normal_top, normal_bottom, hover, selected, pressed, border, accent
    ):
        self._glass_normal_top = QColor(normal_top)
        self._glass_normal_bottom = QColor(normal_bottom)
        self._glass_hover = QColor(hover)
        self._glass_selected = QColor(selected)
        self._glass_pressed = QColor(pressed)
        self._glass_border = QColor(border)
        self._glass_accent = QColor(accent)
        self.update()

    @staticmethod
    def _is_keyboard_focus_reason(reason) -> bool:
        return reason in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )

    def focusInEvent(self, event):
        self._keyboard_focus = self._is_keyboard_focus_reason(event.reason())
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        self._keyboard_focus = False
        super().focusOutEvent(event)
        self.update()

    def _paint_glass_surface(self):
        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if outer.width() <= 2 or outer.height() <= 2:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if not self.isEnabled():
            top = QColor(self._glass_normal_top)
            bottom = QColor(self._glass_normal_bottom)
            top.setAlpha(70)
            bottom.setAlpha(55)
            border = QColor(self._glass_border)
            border.setAlpha(45)
        elif self.isDown():
            top = self._glass_pressed
            bottom = self._glass_pressed
            border = self._glass_accent
        elif self.isChecked():
            top = self._glass_selected
            bottom = self._glass_selected
            border = self._glass_accent
        elif self.underMouse():
            top = self._glass_hover
            bottom = self._glass_hover
            border = self._glass_accent
        elif self._keyboard_focus:
            top = self._glass_normal_top
            bottom = self._glass_normal_bottom
            border = self._glass_accent
        else:
            top = self._glass_normal_top
            bottom = self._glass_normal_bottom
            border = self._glass_border

        # Use a filled border ring instead of QSS border + border-top. Both
        # curves and straight edges are rasterized from the same rounded path.
        outer_path = QPainterPath()
        outer_radius = outer.height() / 2.0
        outer_path.addRoundedRect(outer, outer_radius, outer_radius)
        painter.fillPath(outer_path, border)

        ring_width = 1.45 if self.isChecked() else 1.0
        inner = outer.adjusted(
            ring_width, ring_width, -ring_width, -ring_width
        )
        if inner.width() > 0 and inner.height() > 0:
            gradient = QLinearGradient(inner.topLeft(), inner.bottomLeft())
            gradient.setColorAt(0.0, top)
            gradient.setColorAt(1.0, bottom)
            inner_path = QPainterPath()
            inner_radius = inner.height() / 2.0
            inner_path.addRoundedRect(inner, inner_radius, inner_radius)
            painter.fillPath(inner_path, gradient)

        painter.end()


class GlassNavigationButton(GlassButtonSurface, QPushButton):
    """QPushButton with bounded, state-aware icon and caption painting."""

    _LABEL_HORIZONTAL_INSET = 8  # Matches the top navigation QSS padding.
    _ICON_TEXT_SPACING = 4

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._init_glass_surface()

    def _required_hover_width(self):
        """Measure the complete caption and icon using the current state font."""
        has_icon = not self.icon().isNull()
        has_text = bool(self.text())
        icon_width = self.iconSize().width() if has_icon else 0
        spacing = self._ICON_TEXT_SPACING if has_icon and has_text else 0
        text_width = (
            QFontMetrics(self._label_font()).horizontalAdvance(self.text())
            if has_text
            else 0
        )
        return (
            self._LABEL_HORIZONTAL_INSET * 2
            + icon_width
            + spacing
            + text_width
            + 2
        )

    def sizeHint(self):
        return self._hover_size_hint(self._required_hover_width())

    def _label_geometry(self):
        """Keep the icon/caption group inside the button's padded content area."""
        label_area = self.rect().adjusted(
            self._LABEL_HORIZONTAL_INSET,
            0,
            -self._LABEL_HORIZONTAL_INSET,
            0,
        )
        icon = self.icon()
        has_icon = not icon.isNull()
        has_text = bool(self.text())
        icon_size = self.iconSize() if has_icon else QSize(0, 0)
        spacing = (
            self._ICON_TEXT_SPACING
            if has_icon and has_text
            else 0
        )
        font_metrics = QFontMetrics(self._label_font())
        # Keep the full caption while the capsule grows. The painter clips it
        # to the current label area, so no temporary ellipsis flashes during
        # the selected-state width animation.
        shown_text = self.text() if has_text else ""
        text_width = (
            font_metrics.horizontalAdvance(shown_text)
            if shown_text
            else 0
        )
        group_width = icon_size.width() + spacing + text_width
        start_x = label_area.left() + max(
            0,
            (label_area.width() - group_width) // 2,
        )
        icon_rect = QRect(
            start_x,
            (self.height() - icon_size.height()) // 2,
            icon_size.width(),
            icon_size.height(),
        )
        text_rect = QRect(
            start_x + icon_size.width() + spacing,
            0,
            text_width,
            self.height(),
        )
        return label_area, icon_rect, text_rect, shown_text

    def paintEvent(self, event):
        del event
        self._paint_glass_surface()
        label_area, icon_rect, text_rect, shown_text = self._label_geometry()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(self._label_font())
        # The capsule is painted separately. Constrain content to its padded
        # inner area so a heavier selected caption cannot bleed into neighbours.
        painter.setClipRect(label_area)

        palette = self.palette()
        color_group = (
            QPalette.ColorGroup.Disabled
            if not self.isEnabled()
            else palette.currentColorGroup()
        )
        painter.setPen(
            palette.color(color_group, QPalette.ColorRole.ButtonText)
        )

        icon = self.icon()
        if not icon.isNull() and not icon_rect.isEmpty():
            icon_mode = (
                QIcon.Mode.Disabled
                if not self.isEnabled()
                else QIcon.Mode.Active
                if self.underMouse()
                else QIcon.Mode.Normal
            )
            icon_state = (
                QIcon.State.On
                if self.isChecked()
                else QIcon.State.Off
            )
            icon.paint(
                painter,
                icon_rect,
                Qt.AlignmentFlag.AlignCenter,
                icon_mode,
                icon_state,
            )

        if shown_text and not text_rect.isEmpty():
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                shown_text,
            )

        painter.end()

class UpdatesMenuButton(GlassButtonSurface, QToolButton):
    """QToolButton with centered icon/text and a reserved dropdown chevron lane."""

    _LABEL_LEFT_INSET = 16
    _LABEL_RIGHT_INSET = 30
    _ICON_TEXT_SPACING = 7

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_glass_surface()
        self._menu_indicator_color = QColor("#202832")
        self._label_color = QColor("#202832")
        self._menu_indicator_open = False

    def setMenuIndicatorOpen(self, opened):
        """Point the chevron upward only while its popup is open."""
        opened = bool(opened)
        if opened != self._menu_indicator_open:
            self._menu_indicator_open = opened
            self.update()

    def setMenuIndicatorColor(self, color):
        """Set the dropdown chevron to the exact foreground used by the label."""
        resolved = QColor(color)
        if not resolved.isValid():
            return
        if resolved != self._menu_indicator_color:
            self._menu_indicator_color = resolved
            self.update()

    def setLabelColor(self, color):
        """Set the manually painted label to the active theme foreground."""
        resolved = QColor(color)
        if not resolved.isValid():
            return
        if resolved != self._label_color:
            self._label_color = resolved
            self.update()

    def _required_hover_width(self):
        """Measure the complete label while preserving the dropdown chevron lane."""
        has_icon = not self.icon().isNull()
        has_text = bool(self.text())
        icon_width = self.iconSize().width() if has_icon else 0
        spacing = self._ICON_TEXT_SPACING if has_icon and has_text else 0
        text_width = (
            QFontMetrics(self._label_font()).horizontalAdvance(self.text())
            if has_text
            else 0
        )
        return (
            self._LABEL_LEFT_INSET
            + self._LABEL_RIGHT_INSET
            + icon_width
            + spacing
            + text_width
            + 2
        )

    def sizeHint(self):
        return self._hover_size_hint(self._required_hover_width())

    def _label_geometry(self):
        """Center the icon/text pair in the area left of the chevron lane."""
        label_area = self.rect().adjusted(
            self._LABEL_LEFT_INSET,
            0,
            -self._LABEL_RIGHT_INSET,
            0,
        )
        icon = self.icon()
        has_icon = not icon.isNull()
        has_text = bool(self.text())
        icon_size = self.iconSize() if has_icon else QSize(0, 0)
        spacing = (
            self._ICON_TEXT_SPACING
            if has_icon and has_text
            else 0
        )
        font_metrics = QFontMetrics(self._label_font())
        # Keep the full caption while the capsule grows. The painter clips it
        # to the current label area, so no temporary ellipsis flashes during
        # the selected-state width animation.
        shown_text = self.text() if has_text else ""
        text_width = (
            font_metrics.horizontalAdvance(shown_text)
            if shown_text
            else 0
        )
        group_width = icon_size.width() + spacing + text_width
        start_x = label_area.left() + max(
            0,
            (label_area.width() - group_width) // 2,
        )
        icon_rect = QRect(
            start_x,
            (self.height() - icon_size.height()) // 2,
            icon_size.width(),
            icon_size.height(),
        )
        text_rect = QRect(
            start_x + icon_size.width() + spacing,
            0,
            text_width,
            self.height(),
        )
        return label_area, icon_rect, text_rect, shown_text

    def _menu_indicator_path(self):
        """Return the custom chevron geometry in widget coordinates."""
        center_x = self.rect().right() - 13
        center_y = self.rect().bottom() - 8
        path = QPainterPath()
        if self._menu_indicator_open:
            path.moveTo(center_x - 3, center_y + 1)
            path.lineTo(center_x, center_y - 2)
            path.lineTo(center_x + 3, center_y + 1)
        else:
            path.moveTo(center_x - 3, center_y - 1)
            path.lineTo(center_x, center_y + 2)
            path.lineTo(center_x + 3, center_y - 1)
        return path

    def paintEvent(self, event):
        del event
        self._paint_glass_surface()
        label_area, icon_rect, text_rect, shown_text = self._label_geometry()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(self._label_font())
        painter.save()
        painter.setClipRect(label_area)

        text_color = (
            self.palette().color(
                QPalette.ColorGroup.Disabled,
                QPalette.ColorRole.ButtonText,
            )
            if not self.isEnabled()
            else self._label_color
        )
        painter.setPen(text_color)

        icon = self.icon()
        if not icon.isNull() and not icon_rect.isEmpty():
            # The icon is already recolored by _sync_updates_nav_icon().
            # Ask QtAwesome for its normal/off artwork explicitly: using the
            # Active/On variants can return a blank pixmap for generated icons.
            icon_mode = (
                QIcon.Mode.Disabled if not self.isEnabled() else QIcon.Mode.Normal
            )
            icon_pixmap = icon.pixmap(
                self.iconSize(), icon_mode, QIcon.State.Off
            )
            if not icon_pixmap.isNull():
                painter.drawPixmap(icon_rect, icon_pixmap)

        if shown_text and not text_rect.isEmpty():
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                shown_text,
            )

        # The chevron occupies a deliberately reserved lane to the right of
        # label_area. Restore the painter's original clip before drawing it.
        painter.restore()
        if self.menu() is not None:
            pen = QPen(self._menu_indicator_color)
            pen.setWidthF(1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self._menu_indicator_path())

        painter.end()


class HoverIconButton(_ReleaseSafeButton):
    """Push button whose icon follows its normal and hover foreground colors."""

    def __init__(self, text, icon_name, icon_color, parent=None):
        super().__init__(text, parent)
        self._full_text = str(text)
        self._compact = False
        self._icon_name = icon_name
        self._normal_icon_color = str(icon_color)
        self._hover_icon_color = "#ffffff"
        self._hovered = False
        self._sync_icon()
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(self.fullWidthHint(), 32)

    def _sync_icon(self):
        color = self._hover_icon_color if self._hovered else self._normal_icon_color
        self.setIcon(qta.icon(self._icon_name, color=color))

    def setNormalIconColor(self, color):
        self._normal_icon_color = str(color)
        self._sync_icon()

    def setHoverIconColor(self, color):
        self._hover_icon_color = str(color)
        self._sync_icon()

    def setThemeColors(
        self,
        *,
        normal_foreground: str,
        normal_background: str,
        danger_color: str,
        focus_background: str,
    ) -> None:
        """Apply a borderless Exit capsule with an unmistakably red hover state."""
        self._normal_icon_color = str(normal_foreground)
        self._hover_icon_color = "#ffffff"
        self._sync_icon()
        self.setStyleSheet(f"""
            QPushButton#topNavExitButton {{
                color: {normal_foreground};
                background: {normal_background};
                border: none;
                border-radius: 16px;
                padding: 0 11px;
                min-height: 32px;
                max-height: 32px;
                font-size: 9pt;
                font-weight: 700;
            }}
            QPushButton#topNavExitButton[compact="true"] {{
                min-width: 34px;
                max-width: 34px;
                min-height: 34px;
                max-height: 34px;
                border-radius: 17px;
                padding: 0;
            }}
            QPushButton#topNavExitButton[keyboardFocus="true"] {{
                background: {focus_background};
                border: none;
            }}
            QPushButton#topNavExitButton:hover,
            QPushButton#topNavExitButton:pressed {{
                color: #ffffff;
                background: {danger_color};
                border: none;
            }}
        """)

    def setCompact(self, compact):
        compact = bool(compact)
        if compact == self._compact:
            return

        self._compact = compact
        self.setProperty("compact", compact)
        set_localized_text(self, "" if compact else self._full_text)
        self.setAccessibleName("Exit TorProxy")

        if compact:
            self.setFixedSize(34, 34)
            self.setIconSize(QSize(16, 16))
        else:
            self.setIconSize(QSize(17, 17))
            self.setFixedSize(self.fullWidthHint(), 32)

        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def refresh_full_width(self):
        if not self._compact:
            self.setFixedSize(self.fullWidthHint(), 32)

    def sizeHint(self):
        if self._compact:
            return QSize(34, 34)
        return QSize(self.fullWidthHint(), 32)

    def minimumSizeHint(self):
        return self.sizeHint()

    def fullWidthHint(self):
        """Return the translated caption width plus the icon and capsule padding."""
        caption = translate_text(
            self._full_text, str(CONFIG.get("language", "en"))
        )
        return self.fontMetrics().horizontalAdvance(caption) + 17 + 28

    def _set_hovered(self, hovered):
        hovered = bool(hovered)
        if hovered != self._hovered:
            self._hovered = hovered
            self._sync_icon()

    def enterEvent(self, event):
        self._set_hovered(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._set_hovered(False)
        super().leaveEvent(event)


class PageSpinner(QWidget):
    """Small, theme-aware circular activity indicator for deferred page loading."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._phase = 0
        self._accent = QColor("#47a3f2")
        self.setFixedSize(38, 38)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self._timer = QTimer(self)
        self._timer.setInterval(85)
        self._timer.timeout.connect(self._advance)
        self.hide()

    def set_accent(self, color: str) -> None:
        selected = QColor(str(color))
        if selected.isValid() and selected != self._accent:
            self._accent = selected
            self.update()

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
        self.show()

    def stop(self) -> None:
        self._timer.stop()

    def _advance(self) -> None:
        self._phase = (self._phase + 1) % 12
        self.update()

    def paintEvent(self, event) -> None:
        if not self.isVisible():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        center_x = self.width() / 2.0
        center_y = self.height() / 2.0
        inner_radius = 7.0
        outer_radius = 14.0
        for index in range(12):
            distance = (self._phase - index) % 12
            alpha = max(28, int(255 * (1.0 - distance / 12.0) ** 1.7))
            color = QColor(self._accent)
            color.setAlpha(alpha)
            angle = (index * math.tau / 12.0) - math.pi / 2.0
            start = QPointF(
                center_x + math.cos(angle) * inner_radius,
                center_y + math.sin(angle) * inner_radius,
            )
            finish = QPointF(
                center_x + math.cos(angle) * outer_radius,
                center_y + math.sin(angle) * outer_radius,
            )
            painter.setPen(
                QPen(
                    color,
                    2.2,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            painter.drawLine(start, finish)
        painter.end()


class DeferredPagePlaceholder(QWidget):
    """Visible, retryable loading surface for a page that is not ready yet."""

    retry_requested = Signal()

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self._page_title = str(title)
        self.setObjectName("deferredPagePlaceholder")
        self.setMinimumSize(0, 0)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addStretch(1)

        self.content = QWidget(self)
        self.content.setObjectName("deferredPageLoadingContent")
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self.title_label = QLabel(self.content)
        self.title_label.setObjectName("deferredPageLoadingTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.detail_label = QLabel(self.content)
        self.detail_label.setObjectName("deferredPageLoadingDetail")
        self.detail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_label.setWordWrap(True)
        self.detail_label.setMaximumWidth(440)

        self.spinner = PageSpinner(self.content)
        self._is_loading = False
        self._loading_started_at = 0.0
        self._spinner_reveal_timer = QTimer(self)
        self._spinner_reveal_timer.setSingleShot(True)
        self._spinner_reveal_timer.setInterval(110)
        self._spinner_reveal_timer.timeout.connect(self._reveal_spinner_if_loading)

        self.retry_button = QPushButton("Try again", self.content)
        self.retry_button.setObjectName("deferredPageRetry")
        self.retry_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retry_button.setFixedHeight(36)
        self.retry_button.clicked.connect(self.retry_requested.emit)

        content_layout.addWidget(self.title_label)
        content_layout.addWidget(self.detail_label)
        content_layout.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        content_layout.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addWidget(self.content, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)

        self.apply_theme(CONFIG.get("mode", "dark"))
        self.set_queued()

    def apply_theme(self, mode: str) -> None:
        p = desktop_palette(mode)
        title, detail, track, accent = p.text, p.muted, p.surface, p.accent
        self.content.setStyleSheet("background: transparent;")
        self.title_label.setStyleSheet(
            f"background: transparent; color: {title}; font-size: 16px; font-weight: 700;"
        )
        self.detail_label.setStyleSheet(
            f"background: transparent; color: {detail}; font-size: 12px;"
        )
        self.spinner.set_accent(accent)
        self.retry_button.setStyleSheet(
            f"QPushButton#deferredPageRetry {{ color: {title}; background: {track}; "
            f"border: 1px solid {accent}; border-radius: 8px; padding: 0 16px; }}"
            f"QPushButton#deferredPageRetry:hover {{ background: {p.hover}; }}"
        )
        self._torproxy_theme_signature = (mode, visual_theme_key())

    def _reveal_spinner_if_loading(self) -> None:
        if self._is_loading and self.isVisible():
            self.spinner.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # If the user returns to a page while it is still loading, do not leave
        # the loading surface without an indicator after a hidden interval.
        if self._is_loading and self.spinner.isHidden() and not self._spinner_reveal_timer.isActive():
            elapsed_ms = int((time.monotonic() - self._loading_started_at) * 1000)
            remaining_ms = max(0, 110 - elapsed_ms)
            self._spinner_reveal_timer.start(remaining_ms)

    def hideEvent(self, event) -> None:
        self._spinner_reveal_timer.stop()
        self.spinner.stop()
        self.spinner.hide()
        super().hideEvent(event)

    def set_queued(self) -> None:
        self._is_loading = False
        self._spinner_reveal_timer.stop()
        self.title_label.hide()
        self.detail_label.hide()
        self.spinner.stop()
        self.spinner.hide()
        self.retry_button.hide()

    def set_loading(self) -> None:
        # Begin the page load immediately; reveal the spinner only if the page
        # is still pending after the short anti-flicker threshold.
        self._is_loading = True
        self._loading_started_at = time.monotonic()
        self.title_label.hide()
        self.detail_label.hide()
        self.retry_button.hide()
        self._spinner_reveal_timer.start()
        self.spinner.stop()
        self.spinner.hide()

    def set_ready(self) -> None:
        self.set_queued()

    def set_error(self, error: Exception | str) -> None:
        self._is_loading = False
        self._spinner_reveal_timer.stop()
        detail = " ".join(str(error or "Unknown error").split())
        if len(detail) > 260:
            detail = detail[:257] + "..."
        set_localized_text(self.title_label, f"{self._page_title} could not be loaded")
        set_localized_text(self.detail_label, f"{detail}\nYou can retry without restarting TorProxy.")
        self.title_label.show()
        self.detail_label.show()
        self.spinner.stop()
        self.spinner.hide()
        self.retry_button.show()
