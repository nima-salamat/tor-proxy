"""Platform-neutral geometry helpers and Win32 constants for the custom main-window frame."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QPoint, QRect


# Native hit-test values used by custom Windows title bars and resize borders.
_HTCLIENT = 1
_HTCAPTION = 2
_HTMAXBUTTON = 9
_HTLEFT = 10
_HTRIGHT = 11
_HTTOP = 12
_HTTOPLEFT = 13
_HTTOPRIGHT = 14
_HTBOTTOM = 15
_HTBOTTOMLEFT = 16
_HTBOTTOMRIGHT = 17
_WM_NCCALCSIZE = 0x0083
_WM_NCHITTEST = 0x0084
def _register_torproxy_installer_message() -> int:
    """Register a process-independent private Windows message for the installer."""
    if sys.platform != "win32":
        return 0
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        register_message = user32.RegisterWindowMessageW
        register_message.argtypes = (wintypes.LPCWSTR,)
        register_message.restype = wintypes.UINT
        return int(register_message("TorProxy.InstallerShutdown.v1"))
    except (AttributeError, OSError, TypeError, ValueError):
        return 0


_WM_APP_TORPROXY_INSTALLER_SHUTDOWN = _register_torproxy_installer_message()
_WM_SYSKEYDOWN = 0x0104
_WM_SYSCOMMAND = 0x0112
_WM_NCRBUTTONUP = 0x00A5
_SC_KEYMENU = 0xF100
_SC_MOVE = 0xF010
_SC_SIZE = 0xF000
_SC_CLOSE = 0xF060
_VK_SPACE = 0x20
_WM_DPICHANGED = 0x02E0
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_DWMWA_BORDER_COLOR = 34
_DWMWA_COLOR_NONE = 0xFFFFFFFE
_WM_NCMOUSEMOVE = 0x00A0
_WM_NCMOUSEMOVE = 0x00A0
_WM_NCLBUTTONDOWN = 0x00A1
_WM_NCLBUTTONUP = 0x00A2
_WM_NCLBUTTONDBLCLK = 0x00A3
_WM_MOUSEMOVE = 0x0200
_WM_LBUTTONUP = 0x0202
_WM_CAPTURECHANGED = 0x0215
_WM_NCMOUSELEAVE = 0x02A2
_WM_MOVING = 0x0216
_WM_SIZING = 0x0214
_WM_ENTERSIZEMOVE = 0x0231
_WM_EXITSIZEMOVE = 0x0232

# A custom Qt title bar still needs an overlapped top-level HWND on Windows.
# These styles let the shell perform native minimize/restore and taskbar effects.
_WS_POPUP = 0x80000000
_WS_CAPTION = 0x00C00000
_WS_SYSMENU = 0x00080000
_WS_THICKFRAME = 0x00040000
_WS_MINIMIZEBOX = 0x00020000
_WS_MAXIMIZEBOX = 0x00010000
_WS_OVERLAPPEDWINDOW = (
    _WS_CAPTION | _WS_SYSMENU | _WS_THICKFRAME
    | _WS_MINIMIZEBOX | _WS_MAXIMIZEBOX
)



class _MONITORINFO(ctypes.Structure):
    _fields_ = (
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    )


def _native_point_to_logical(point, dpi_scale=1.0):
    """Convert physical screen pixels to Qt logical coordinates for one monitor."""
    try:
        ratio = max(0.1, float(dpi_scale))
    except (TypeError, ValueError):
        ratio = 1.0
    return QPoint(round(point.x() / ratio), round(point.y() / ratio))


def _native_resize_hit_test(point, window_rect, border=8):
    """Return the Win32 resize hit-test code for an edge or corner."""
    if border <= 0 or not window_rect.contains(point):
        return None

    on_left = point.x() < window_rect.left() + border
    on_right = point.x() > window_rect.right() - border
    on_top = point.y() < window_rect.top() + border
    on_bottom = point.y() > window_rect.bottom() - border

    if on_top and on_left:
        return _HTTOPLEFT
    if on_top and on_right:
        return _HTTOPRIGHT
    if on_bottom and on_left:
        return _HTBOTTOMLEFT
    if on_bottom and on_right:
        return _HTBOTTOMRIGHT
    if on_left:
        return _HTLEFT
    if on_right:
        return _HTRIGHT
    if on_top:
        return _HTTOP
    if on_bottom:
        return _HTBOTTOM
    return None


def _native_resize_border(dpi_scale: float, logical_border: int = 8) -> int:
    """Scale the logical resize grab band into the active window DPI space."""
    try:
        scale = max(1.0, float(dpi_scale))
    except (TypeError, ValueError, OverflowError):
        scale = 1.0
    try:
        logical = max(1, int(logical_border))
    except (TypeError, ValueError, OverflowError):
        logical = 8
    return max(1, round(logical * scale))


def _native_titlebar_hit_test(point, titlebar_rect, maximize_rect, other_button_rects):
    """Use Windows' native maximize hit target while keeping other Qt controls client-side."""
    if maximize_rect.contains(point):
        # This Win32 hit code enables the operating system's own Snap Layouts flyout.
        return _HTMAXBUTTON
    if any(rect.contains(point) for rect in other_button_rects):
        return _HTCLIENT
    if titlebar_rect.contains(point):
        # Blank caption space supports native dragging and the Alt+Space system menu.
        return _HTCAPTION
    return None


def _clamp_window_rect_to_work_area(
    window_rect, work_area, visible_width=88, visible_titlebar=28
):
    """Keep a useful grab area visible without issuing another window move."""
    width = max(1, int(window_rect.width()))
    height = max(1, int(window_rect.height()))
    visible_width = min(max(1, int(visible_width)), width, max(1, work_area.width()))
    visible_titlebar = min(
        max(1, int(visible_titlebar)), height, max(1, work_area.height())
    )

    min_x = work_area.left() - width + visible_width
    max_x = work_area.right() - visible_width + 1
    min_y = work_area.top()
    max_y = work_area.bottom() - visible_titlebar + 1

    left = min(max(window_rect.left(), min_x), max_x)
    top = min(max(window_rect.top(), min_y), max_y)
    return QRect(left, top, width, height)



def _supports_native_window_corners(build_number: int | None = None) -> bool:
    """Return whether this build supports DWM's Windows 11 corner preference."""
    if build_number is None:
        try:
            build_number = sys.getwindowsversion().build
        except (AttributeError, OSError, TypeError, ValueError):
            return False
    try:
        return int(build_number) >= 22000
    except (TypeError, ValueError, OverflowError):
        return False


def _native_main_window_style(style):
    """Keep a Qt custom frame while exposing normal Windows main-window semantics."""
    current_style = int(style) & 0xFFFFFFFF
    return (current_style & ~_WS_POPUP) | _WS_OVERLAPPEDWINDOW
