"""TorProxy's shared desktop presentation tokens (Qt logical pixels)."""

import re
from dataclasses import dataclass, replace
from functools import lru_cache


@dataclass(frozen=True)
class DesktopPalette:
    canvas: str
    surface: str
    header: str
    field: str
    border: str
    text: str
    muted: str
    disabled: str
    accent: str          # Foreground on neutral surfaces
    primary: str         # Filled action with white foreground
    primary_hover: str
    selected: str       # Tinted selection with accent foreground
    hover: str
    pressed: str
    success: str
    warning: str
    danger: str


LIGHT = DesktopPalette(
    "#f6f5f8", "#ffffff", "#f0edf4", "#f8f7fa", "#dcd7e3",
    "#25212c", "#625b6c", "#82798d", "#5c318d", "#673b9b", "#583184",
    "#eae0f5", "#f0eaf6", "#e1d6ed", "#18704e", "#825413", "#a62d49",
)
DARK = DesktopPalette(
    "#211f25", "#2a272f", "#25222b", "#211e26", "#443e4d",
    "#f4f0f8", "#c1b7cc", "#968ba2", "#d4b5ff", "#7847ad", "#8655bc",
    "#443354", "#37303f", "#4b3d58", "#7ad8ae", "#f0c077", "#ff9aab",
)


@dataclass(frozen=True)
class VisualTheme:
    name: str
    motion: str
    light: DesktopPalette
    dark: DesktopPalette


def _palette(neutral, interaction, base):
    return replace(base, **dict(zip(
        ("canvas", "surface", "header", "field", "border", "text", "muted", "disabled",
         "accent", "primary", "primary_hover", "selected", "hover", "pressed"),
        (*neutral.split(), *interaction.split()),
    )))


VISUAL_THEMES = {
    "violet": VisualTheme("Violet", "ripple", LIGHT, DARK),
    "lagoon": VisualTheme(
        "Lagoon", "orbit",
        _palette("#eff7f6 #fbfefd #e0f0ee #f3f9f8 #c7dedb #172e2d #45615f #607e7b",
                 "#00615c #086762 #07524e #d4ebe8 #e2f2f0 #c5e4e0", LIGHT),
        _palette("#142423 #1c2e2e #172827 #152726 #3c5452 #e7f6f3 #b0cbc7 #8aaba7",
                 "#87e1d4 #116c65 #13746b #244a46 #28403e #345653", DARK),
    ),
    "ember": VisualTheme(
        "Ember", "sparks",
        _palette("#fbf4ed #fffdf8 #f5e7dc #fcf6ee #e6d3c4 #352520 #6d5146 #886e63",
                 "#883c20 #973f21 #7d331b #f6dfd1 #f8eade #f0d3c0", LIGHT),
        _palette("#2c211d #382a24 #30231e #2b211d #564039 #fff1e6 #dfc0b0 #b69a8c",
                 "#ffb692 #9d482b #a24829 #55382c #44322a #5e4033", DARK),
    ),
    "glacier": VisualTheme(
        "Glacier", "breathe",
        _palette("#eef4fb #fbfdff #e5eef9 #f4f8fd #ccdcec #1c2e42 #495f78 #657b94",
                 "#155294 #225c9a #194c83 #d9e9fa #e4eef9 #cedff3", LIGHT),
        _palette("#182434 #202e41 #192737 #182537 #3c5068 #edf4ff #bbcee3 #93abc5",
                 "#acd4ff #2a5f9c #3267a2 #293f5c #293b52 #364f70", DARK),
    ),
}


def visual_theme_key() -> str:
    from config import CONFIG

    key = CONFIG.get("visual_theme", "violet")
    return key if isinstance(key, str) and key in VISUAL_THEMES else "violet"


def desktop_palette(mode: str, visual_theme: str | None = None) -> DesktopPalette:
    theme = VISUAL_THEMES.get(visual_theme or visual_theme_key(), VISUAL_THEMES["violet"])
    return theme.dark if str(mode).strip().lower() == "dark" else theme.light


def apply_tooltip_palette(mode: str, visual_theme: str | None = None) -> None:
    """Apply theme colors to Qt's native tooltip palette on every platform.

    QToolTip renders with QPalette's Inactive color group. A stylesheet rule
    alone is not reliable with every native platform style, so set both
    tooltip-specific palette roles explicitly as well.
    """
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QToolTip

    palette_tokens = desktop_palette(mode, visual_theme)
    # The current dark QDarkStyle tooltip reads almost black. Use the theme's
    # tinted selection surface instead, which remains distinct from Home while
    # preserving the theme's high-contrast foreground.
    tooltip_surface = (
        palette_tokens.selected
        if str(mode).strip().lower() == "dark"
        else palette_tokens.surface
    )
    tooltip_palette = QToolTip.palette()
    for group in (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Disabled,
        QPalette.ColorGroup.Inactive,
    ):
        tooltip_palette.setColor(
            group, QPalette.ColorRole.ToolTipBase, QColor(tooltip_surface)
        )
        tooltip_palette.setColor(
            group, QPalette.ColorRole.ToolTipText, QColor(palette_tokens.text)
        )
    QToolTip.setPalette(tooltip_palette)


def navigation_styles(p: DesktopPalette, selector: str) -> str:
    """Tint the checked state, reserving filled color for primary actions."""
    return f"""
        {selector}:hover {{ background: {p.hover}; }}
        {selector}:pressed {{ background: {p.pressed}; }}
        {selector}:checked {{ color: {p.accent}; background: {p.selected}; font-weight: 700; }}
        {selector}:checked:hover {{ background: {p.pressed}; }}
    """


def host_rule_styles(p: DesktopPalette) -> str:
    return f"""
        QLabel#hostPageIcon {{ background: {p.selected}; border-radius: 8px; }}
        QLabel#hostRuleCount {{ background: {p.selected}; color: {p.accent}; border-radius: 6px; padding: 4px 8px; font-weight: 650; }}
        QLineEdit#hostSearchBox, QLineEdit#hostEntry {{ min-height: 30px; padding: 0 9px; }}
        QFrame#hostListPanel {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px; }}
        QFrame#hostAddPanel {{ background: {p.header}; border: 1px solid {p.border}; border-radius: 8px; }}
        QListWidget#hostRulesList {{ background: transparent; border: 1px solid transparent; }}
        QListWidget#hostRulesList:focus {{ border-color: {p.accent}; }}
        QListWidget#hostRulesList::item {{ min-height: 26px; padding: 4px 8px; border-radius: 5px; }}
        QListWidget#hostRulesList::item:hover {{ background: {p.hover}; }}
        QListWidget#hostRulesList::item:selected {{ background: {p.selected}; color: {p.text}; }}
        QLabel#hostEmptyHint, QLabel#hostStatusLabel {{ color: {p.muted}; }}
        QLabel#hostEmptyHint {{ padding: 12px; }}
        QLabel#hostAddTitle {{ font-weight: 700; }}
        QPushButton#hostPrimaryButton {{ background: {p.primary}; color: white; border: 1px solid {p.primary}; min-height: 30px; padding: 0 11px; font-weight: 700; }}
        QPushButton#hostPrimaryButton:hover {{ background: {p.primary_hover}; }}
    """


def host_rule_menu_styles(p: DesktopPalette) -> str:
    """Use explicit palette colors for the blocked/excluded-host popup menus."""
    return f"""
        QMenu {{
            background: {p.surface}; color: {p.text};
            border: 1px solid {p.border}; padding: 5px;
        }}
        QMenu::item {{
            color: {p.text}; padding: 7px 22px 7px 10px; border-radius: 5px;
        }}
        QMenu::item:selected {{ background: {p.selected}; color: {p.text}; }}
        QMenu::item:disabled {{ color: {p.disabled}; }}
        QMenu::separator {{ background: {p.border}; height: 1px; margin: 4px 8px; }}
    """


def desktop_stylesheet(mode: str, visual_theme: str | None = None) -> str:
    return _cached_stylesheet(mode, visual_theme or visual_theme_key())


def desktop_theme_overrides(mode: str, visual_theme: str | None = None) -> str:
    """Return dynamic color rules for one active widget subtree.

    The large QDarkStyle base is installed once on QApplication at startup.
    Replacing that application-wide stylesheet for each theme change forces Qt
    to repolish every widget in every window. These compact overrides inherit
    its native control artwork and should be scoped to visible pages, dialogs,
    and small desktop-chrome widgets rather than a root containing hidden pages.
    """
    return _cached_theme_overrides(mode, visual_theme or visual_theme_key())


@lru_cache(maxsize=2 * len(VISUAL_THEMES))
def _cached_theme_overrides(mode: str, visual_theme: str) -> str:
    p = desktop_palette(mode, visual_theme)
    return f"""
        QWidget {{ background-color: palette(window); color: palette(window-text); }}
        QLabel, QCheckBox, QRadioButton {{ background: transparent; }}
        QToolTip {{
            background: palette(tooltip-base);
            color: palette(tooltip-text);
            border: 1px solid palette(mid);
            border-radius: 6px;
            padding: 6px 9px;
        }}
        QPushButton, QToolButton {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border}; border-radius: 7px; padding: 4px 9px; min-height: 20px; }}
        QPushButton:hover, QToolButton:hover {{ background: {p.hover}; border-color: {p.border}; }}
        QPushButton:pressed, QToolButton:pressed {{ background: {p.pressed}; }}
        QPushButton:checked, QToolButton:checked {{ background: {p.selected}; color: {p.accent}; }}
        QPushButton, QToolButton, QCheckBox, QRadioButton {{ outline: none; }}
        QPushButton:disabled, QToolButton:disabled {{ background: {p.canvas}; color: {p.disabled}; border-color: {p.border}; }}
        QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QAbstractSpinBox, QAbstractItemView {{
            background: {p.field}; color: {p.text}; border: 1px solid {p.border};
            border-left: 1px solid {p.border}; border-radius: 8px;
            selection-background-color: {p.primary}; selection-color: white;
        }}
        QAbstractSpinBox, QSpinBox, QDoubleSpinBox {{
            border-top: 1px solid {p.border}; border-right: 1px solid {p.border};
            border-bottom: 1px solid {p.border}; border-left: 1px solid {p.border};
            border-radius: 8px; padding: 5px 22px 5px 9px;
        }}
        QAbstractSpinBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
            border: 1px solid {p.accent}; border-left: 1px solid {p.accent};
        }}
        QAbstractSpinBox::up-button {{
            subcontrol-origin: padding; subcontrol-position: top right;
            width: 17px; margin: 2px 2px 0 0;
            background: transparent; border: none;
            border-top-right-radius: 4px;
        }}
        QAbstractSpinBox::down-button {{
            subcontrol-origin: padding; subcontrol-position: bottom right;
            width: 17px; margin: 0 2px 2px 0;
            background: transparent; border: none;
            border-bottom-right-radius: 4px;
        }}
        QAbstractSpinBox::up-button:hover,
        QAbstractSpinBox::down-button:hover {{
            background: {p.hover};
        }}
        QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QAbstractItemView:focus {{ border-color: {p.accent}; }}
        QMenu {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border}; padding: 5px; }}
        QMenu::item {{ padding: 6px 20px 6px 10px; border-radius: 5px; }}
        QMenu::item:selected {{ background: {p.selected}; color: {p.text}; }}
        QMenu::item:disabled {{ color: {p.disabled}; }}
        QMenu::separator {{ background: {p.border}; height: 1px; margin: 4px 8px; }}
        QScrollBar:vertical, QScrollBar:horizontal {{ background: {p.canvas}; }}
        QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {p.border}; }}
        QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: {p.disabled}; }}
        QProgressBar {{ background: {p.field}; color: {p.text}; border-color: {p.border}; }}
        QProgressBar::chunk {{ background: {p.primary}; }}
        QLabel[desktopRole="title"] {{ color: {p.text}; font-size: 14pt; font-weight: 700; }}
        QLabel[desktopRole="subtitle"] {{ color: {p.muted}; font-size: 9pt; }}
    """


@lru_cache(maxsize=2 * len(VISUAL_THEMES))
def _cached_stylesheet(mode: str, visual_theme: str) -> str:
    # Keep QDarkStyle's resources and native control artwork (checks, arrows,
    # progress widgets). Page-specific styles still take precedence as before.
    import qdarkstyle
    from qdarkstyle.dark.palette import DarkPalette
    from qdarkstyle.light.palette import LightPalette

    base = qdarkstyle.load_stylesheet(palette=DarkPalette() if mode == "dark" else LightPalette())
    # Strip only button focus selectors, preserving hover/press and editor focus.
    # In particular, QDarkStyle otherwise swaps the glyph even on mouse focus.
    base = re.sub(r"/\*.*?\*/", "", base, flags=re.S)

    def button_focus_rule(match):
        selectors = [selector.strip() for selector in match[1].split(",")]
        selectors = [s for s in selectors if not (
            re.search(r"\bQ(?:PushButton|ToolButton|AbstractButton|CheckBox|RadioButton)\b", s)
            and re.search(r":focus\b", s)
        )]
        return ", ".join(selectors) + " {" + match[2] + "}\n" if selectors else ""

    base = re.sub(r"([^{}]+)\{([^{}]*)\}", button_focus_rule, base)

    # QToolTip is a native top-level popup on Linux. An application-wide
    # QDarkStyle selector overrides QToolTip.setPalette(), and the main-window
    # stylesheet cannot reach that popup. Remove only tooltip selectors so the
    # explicit palette above can control all color groups without replacing or
    # repolishing the application-wide stylesheet when the theme changes.
    def remove_tooltip_rule(match):
        selectors = [selector.strip() for selector in match[1].split(",")]
        selectors = [
            selector for selector in selectors
            if not re.search(r"\bQToolTip\b", selector)
        ]
        return ", ".join(selectors) + " {" + match[2] + "}\n" if selectors else ""

    base = re.sub(r"([^{}]+)\{([^{}]*)\}", remove_tooltip_rule, base)
    return base + _cached_theme_overrides(mode, visual_theme)
