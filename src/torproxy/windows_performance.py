"""Reversible, best-effort Windows scheduling hints for short interactive work.

The helper changes only the calling thread, never the whole process. Native API
failures are deliberately non-fatal, and every setting owned by this helper is
returned to its normal state even when the guarded operation raises.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import ctypes
import logging
import os
from ctypes import wintypes
from threading import local

LOGGER = logging.getLogger(__name__)
IS_WINDOWS = os.name == "nt"

_THREAD_PRIORITY_ABOVE_NORMAL = 1
_THREAD_PRIORITY_BELOW_NORMAL = -1
_THREAD_PRIORITY_ERROR_RETURN = 0x7FFFFFFF
_THREAD_POWER_THROTTLING_CLASS = 3  # ThreadPowerThrottling
_THREAD_POWER_THROTTLING_CURRENT_VERSION = 1
_THREAD_POWER_THROTTLING_EXECUTION_SPEED = 0x1

_THREAD_SCOPE = local()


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

    # ThreadPowerThrottling is available on supported Windows 11 builds.
    # Older builds simply fall back to the reversible thread-priority request.
    function = getattr(kernel32, "SetThreadInformation", None)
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


def _thread_power_state(*, high_qos: bool):
    execution_speed = _THREAD_POWER_THROTTLING_EXECUTION_SPEED
    return _ThreadPowerThrottlingState(
        _THREAD_POWER_THROTTLING_CURRENT_VERSION,
        execution_speed if high_qos else 0,
        0,
    )


@contextmanager
def temporary_interactive_thread_priority(
    operation: str = "interactive-load",
) -> Iterator[None]:
    """Temporarily favor the current thread, then return it to normal policy.

    On Windows this requests THREAD_PRIORITY_ABOVE_NORMAL only when the current
    priority is lower. Where supported, it also opts the thread out of
    execution-speed throttling (HighQoS) for the duration of the scope.

    Windows does not expose a documented getter for ThreadPowerThrottling.
    TorProxy therefore owns this thread-level override and returns it to the
    inherited/system-managed policy (ControlMask=0) after the outermost scope.
    Nested scopes share one request so an inner exit cannot prematurely reset
    the priority or QoS of an outer page load.

    Unsupported APIs and access failures are ignored so normal page loading
    always continues. This is a scheduling hint, not a reservation of CPU/RAM
    or a guarantee against a slow synchronous Qt widget constructor.
    """
    scope = getattr(_THREAD_SCOPE, "scope", None)
    owns_scope = scope is None
    if owns_scope:
        scope = {
            "depth": 0,
            "kernel32": None,
            "thread_handle": None,
            "previous_priority": None,
            "priority_changed": False,
            "power_state_changed": False,
        }
        _THREAD_SCOPE.scope = scope

    scope["depth"] += 1

    if owns_scope and IS_WINDOWS:
        try:
            kernel32 = _load_kernel32()
            thread_handle = kernel32.GetCurrentThread()
            scope["kernel32"] = kernel32
            scope["thread_handle"] = thread_handle

            current_priority = int(kernel32.GetThreadPriority(thread_handle))
            if (
                current_priority != _THREAD_PRIORITY_ERROR_RETURN
                and current_priority < _THREAD_PRIORITY_ABOVE_NORMAL
                and kernel32.SetThreadPriority(
                    thread_handle, _THREAD_PRIORITY_ABOVE_NORMAL
                )
            ):
                scope["previous_priority"] = current_priority
                scope["priority_changed"] = True
                LOGGER.debug(
                    "Raised current-thread priority temporarily for %s.",
                    operation,
                )

            set_thread_information = getattr(
                kernel32, "SetThreadInformation", None
            )
            if set_thread_information is not None:
                high_qos_state = _thread_power_state(high_qos=True)
                if set_thread_information(
                    thread_handle,
                    _THREAD_POWER_THROTTLING_CLASS,
                    ctypes.byref(high_qos_state),
                    ctypes.sizeof(high_qos_state),
                ):
                    scope["power_state_changed"] = True
                    LOGGER.debug(
                        "Requested temporary thread HighQoS for %s.",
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
        scope["depth"] -= 1
        if scope["depth"] == 0:
            kernel32 = scope["kernel32"]
            thread_handle = scope["thread_handle"]
            try:
                # Restore Windows-managed QoS first. ControlMask=0 relinquishes
                # the explicit per-thread override and lets Windows decide.
                if (
                    scope["power_state_changed"]
                    and kernel32 is not None
                    and thread_handle is not None
                ):
                    try:
                        normal_power_state = _thread_power_state(high_qos=False)
                        restored = kernel32.SetThreadInformation(
                            thread_handle,
                            _THREAD_POWER_THROTTLING_CLASS,
                            ctypes.byref(normal_power_state),
                            ctypes.sizeof(normal_power_state),
                        )
                        if not restored:
                            LOGGER.debug(
                                "Could not return thread QoS to Windows management "
                                "after %s (Windows error %s).",
                                operation,
                                ctypes.get_last_error(),
                            )
                    except Exception:
                        LOGGER.debug(
                            "Could not restore Windows-managed thread QoS after %s.",
                            operation,
                            exc_info=True,
                        )

                if (
                    scope["priority_changed"]
                    and kernel32 is not None
                    and thread_handle is not None
                ):
                    try:
                        if not kernel32.SetThreadPriority(
                            thread_handle, scope["previous_priority"]
                        ):
                            LOGGER.debug(
                                "Could not restore the previous thread priority "
                                "after %s (Windows error %s).",
                                operation,
                                ctypes.get_last_error(),
                            )
                    except Exception:
                        LOGGER.debug(
                            "Could not restore the previous thread priority after %s.",
                            operation,
                            exc_info=True,
                        )
            finally:
                try:
                    del _THREAD_SCOPE.scope
                except AttributeError:
                    pass



@contextmanager
def temporary_background_thread_priority(
    operation: str = "background-preload",
) -> Iterator[None]:
    """Temporarily yield CPU scheduling to interactive work during quiet preloads.

    This helper is intended for short GUI-thread tasks which cannot be moved to a
    worker because they create or mutate QWidget instances. It lowers only the
    calling thread on Windows, opts that thread into the OS execution-speed
    throttling policy where available, and restores the inherited policy before
    returning to the event loop. It is deliberately fail-open on unsupported
    Windows versions and on non-Windows platforms.
    """
    if not IS_WINDOWS or getattr(_THREAD_SCOPE, "scope", None) is not None:
        yield
        return

    kernel32 = None
    thread_handle = None
    previous_priority = None
    priority_changed = False
    power_state_changed = False

    try:
        kernel32 = _load_kernel32()
        thread_handle = kernel32.GetCurrentThread()
        current_priority = int(kernel32.GetThreadPriority(thread_handle))
        if (
            current_priority != _THREAD_PRIORITY_ERROR_RETURN
            and current_priority > _THREAD_PRIORITY_BELOW_NORMAL
            and kernel32.SetThreadPriority(
                thread_handle, _THREAD_PRIORITY_BELOW_NORMAL
            )
        ):
            previous_priority = current_priority
            priority_changed = True

        set_thread_information = getattr(
            kernel32, "SetThreadInformation", None
        )
        if set_thread_information is not None:
            background_state = _ThreadPowerThrottlingState(
                _THREAD_POWER_THROTTLING_CURRENT_VERSION,
                _THREAD_POWER_THROTTLING_EXECUTION_SPEED,
                _THREAD_POWER_THROTTLING_EXECUTION_SPEED,
            )
            power_state_changed = bool(
                set_thread_information(
                    thread_handle,
                    _THREAD_POWER_THROTTLING_CLASS,
                    ctypes.byref(background_state),
                    ctypes.sizeof(background_state),
                )
            )
    except Exception:
        LOGGER.debug(
            "Could not apply the background scheduling hint for %s; "
            "continuing with the platform defaults.",
            operation,
            exc_info=True,
        )

    try:
        yield
    finally:
        if power_state_changed and kernel32 is not None and thread_handle is not None:
            try:
                # ControlMask=0 relinquishes the override to Windows.
                normal_power_state = _ThreadPowerThrottlingState(
                    _THREAD_POWER_THROTTLING_CURRENT_VERSION, 0, 0
                )
                if not kernel32.SetThreadInformation(
                    thread_handle,
                    _THREAD_POWER_THROTTLING_CLASS,
                    ctypes.byref(normal_power_state),
                    ctypes.sizeof(normal_power_state),
                ):
                    LOGGER.debug(
                        "Could not restore Windows-managed thread QoS after %s "
                        "(Windows error %s).",
                        operation,
                        ctypes.get_last_error(),
                    )
            except Exception:
                LOGGER.debug(
                    "Could not restore Windows-managed thread QoS after %s.",
                    operation,
                    exc_info=True,
                )

        if priority_changed and kernel32 is not None and thread_handle is not None:
            try:
                if not kernel32.SetThreadPriority(thread_handle, previous_priority):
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
