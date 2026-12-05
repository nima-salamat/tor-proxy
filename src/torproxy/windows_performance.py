"""Reversible, best-effort Windows scheduling hints for short interactive work.

The helper changes only the calling thread, never the whole process. Native API
failures are deliberately non-fatal, and every setting that was changed is
restored even when the guarded operation raises.
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import logging
import os
from ctypes import wintypes
from typing import Iterator

LOGGER = logging.getLogger(__name__)
IS_WINDOWS = os.name == "nt"

_THREAD_PRIORITY_ABOVE_NORMAL = 1
_THREAD_PRIORITY_ERROR_RETURN = 0x7FFFFFFF
_THREAD_POWER_THROTTLING_CLASS = 3  # ThreadPowerThrottling
_THREAD_POWER_THROTTLING_CURRENT_VERSION = 1
_THREAD_POWER_THROTTLING_EXECUTION_SPEED = 0x1


class _ThreadPowerThrottlingState(ctypes.Structure):
    """Fixed-width representation of THREAD_POWER_THROTTLING_STATE."""

    _fields_ = [
        ("Version", ctypes.c_uint32),
        ("ControlMask", ctypes.c_uint32),
        ("StateMask", ctypes.c_uint32),
    ]


_KERNEL32 = None


def _bind(function, argtypes, restype):
    function.argtypes = argtypes
    function.restype = restype
    return function


def _load_kernel32():
    """Load and type the small subset of kernel32 APIs used by this module."""
    global _KERNEL32
    if _KERNEL32 is not None:
        return _KERNEL32

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _bind(kernel32.GetCurrentThread, (), wintypes.HANDLE)
    _bind(kernel32.GetThreadPriority, (wintypes.HANDLE,), ctypes.c_int)
    _bind(
        kernel32.SetThreadPriority,
        (wintypes.HANDLE, ctypes.c_int),
        wintypes.BOOL,
    )

    # ThreadPowerThrottling is not available on every supported Windows build.
    # Treat it as an optional enhancement; ABOVE_NORMAL remains the fallback.
    for name in ("GetThreadInformation", "SetThreadInformation"):
        function = getattr(kernel32, name, None)
        if function is not None:
            _bind(
                function,
                (
                    wintypes.HANDLE,
                    ctypes.c_int,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                ),
                wintypes.BOOL,
            )

    _KERNEL32 = kernel32
    return kernel32


def _copy_power_state(state: _ThreadPowerThrottlingState):
    return _ThreadPowerThrottlingState(
        state.Version,
        state.ControlMask,
        state.StateMask,
    )


@contextmanager
def temporary_interactive_thread_priority(
    operation: str = "interactive-load",
) -> Iterator[None]:
    """Temporarily favor the current thread, then restore its exact prior state.

    On Windows this requests THREAD_PRIORITY_ABOVE_NORMAL only when the current
    priority is lower, and disables execution-speed throttling only when the
    thread's previous power-throttling state can first be queried for exact
    restoration. Unsupported APIs and access failures are ignored so normal
    page loading always continues.

    This is a scheduling hint, not a reservation of CPU/RAM or a guarantee
    against a slow synchronous Qt widget constructor.
    """
    kernel32 = None
    thread_handle = None
    previous_priority = None
    priority_changed = False
    previous_power_state = None
    power_state_changed = False

    if IS_WINDOWS:
        try:
            kernel32 = _load_kernel32()
            thread_handle = kernel32.GetCurrentThread()

            current_priority = int(kernel32.GetThreadPriority(thread_handle))
            if (
                current_priority != _THREAD_PRIORITY_ERROR_RETURN
                and current_priority < _THREAD_PRIORITY_ABOVE_NORMAL
            ):
                if kernel32.SetThreadPriority(
                    thread_handle, _THREAD_PRIORITY_ABOVE_NORMAL
                ):
                    previous_priority = current_priority
                    priority_changed = True
                    LOGGER.debug(
                        "Raised current-thread priority temporarily for %s.",
                        operation,
                    )

            get_thread_information = getattr(
                kernel32, "GetThreadInformation", None
            )
            set_thread_information = getattr(
                kernel32, "SetThreadInformation", None
            )
            if (
                get_thread_information is not None
                and set_thread_information is not None
            ):
                current_power_state = _ThreadPowerThrottlingState()
                queried = get_thread_information(
                    thread_handle,
                    _THREAD_POWER_THROTTLING_CLASS,
                    ctypes.byref(current_power_state),
                    ctypes.sizeof(current_power_state),
                )
                if queried:
                    execution_speed = _THREAD_POWER_THROTTLING_EXECUTION_SPEED
                    requested_power_state = _ThreadPowerThrottlingState(
                        current_power_state.Version
                        or _THREAD_POWER_THROTTLING_CURRENT_VERSION,
                        current_power_state.ControlMask | execution_speed,
                        current_power_state.StateMask & ~execution_speed,
                    )
                    if (
                        requested_power_state.ControlMask
                        != current_power_state.ControlMask
                        or requested_power_state.StateMask
                        != current_power_state.StateMask
                    ) and set_thread_information(
                        thread_handle,
                        _THREAD_POWER_THROTTLING_CLASS,
                        ctypes.byref(requested_power_state),
                        ctypes.sizeof(requested_power_state),
                    ):
                        previous_power_state = _copy_power_state(
                            current_power_state
                        )
                        power_state_changed = True
                        LOGGER.debug(
                            "Disabled execution-speed throttling temporarily for %s.",
                            operation,
                        )
        except Exception:
            # QoS is optional. A native API failure must never prevent a page
            # from opening or replace its normal error/retry handling.
            LOGGER.debug(
                "Could not apply the Windows interactive scheduling hint for %s; "
                "continuing with default scheduling.",
                operation,
                exc_info=True,
            )

    try:
        yield
    finally:
        # Restore power policy first and thread priority second. Each restore
        # is independent: failure in one must not skip the other.
        if (
            power_state_changed
            and kernel32 is not None
            and thread_handle is not None
        ):
            try:
                restored = kernel32.SetThreadInformation(
                    thread_handle,
                    _THREAD_POWER_THROTTLING_CLASS,
                    ctypes.byref(previous_power_state),
                    ctypes.sizeof(previous_power_state),
                )
                if not restored:
                    LOGGER.debug(
                        "Could not restore the previous thread power policy "
                        "after %s (Windows error %s).",
                        operation,
                        ctypes.get_last_error(),
                    )
            except Exception:
                LOGGER.debug(
                    "Could not restore the previous thread power policy after %s.",
                    operation,
                    exc_info=True,
                )

        if (
            priority_changed
            and kernel32 is not None
            and thread_handle is not None
        ):
            try:
                if not kernel32.SetThreadPriority(
                    thread_handle, previous_priority
                ):
                    LOGGER.debug(
                        "Could not restore the previous thread priority after %s "
                        "(Windows error %s).",
                        operation,
                        ctypes.get_last_error(),
                    )
            except Exception:
                LOGGER.debug(
                    "Could not restore the previous thread priority after %s.",
                    operation,
                    exc_info=True,
                )
