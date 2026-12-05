"""Tests for fail-open and reversible Windows thread scheduling hints."""

from __future__ import annotations

import ctypes

import pytest

from torproxy import windows_performance as performance


class _NativeFunction:
    """Callable stand-in for a ctypes function with assignable signatures."""

    def __init__(self, callback):
        self.callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self.callback(*args)


class _FakeKernel32:
    def __init__(self, *, priority=0, power_api=True):
        self.priority = priority
        self.priority_calls = []
        self.power_calls = []
        self.power_state = performance._ThreadPowerThrottlingState(
            performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
            performance._THREAD_POWER_THROTTLING_EXECUTION_SPEED,
            performance._THREAD_POWER_THROTTLING_EXECUTION_SPEED,
        )

        self.GetCurrentThread = _NativeFunction(lambda: 0x1234)
        self.GetThreadPriority = _NativeFunction(self._get_priority)
        self.SetThreadPriority = _NativeFunction(self._set_priority)

        if power_api:
            self.SetThreadInformation = _NativeFunction(self._set_power_state)

    def _get_priority(self, thread_handle):
        assert thread_handle == 0x1234
        return self.priority

    def _set_priority(self, thread_handle, new_priority):
        assert thread_handle == 0x1234
        self.priority_calls.append(new_priority)
        self.priority = new_priority
        return 1

    def _set_power_state(self, thread_handle, information_class, value, size):
        assert thread_handle == 0x1234
        assert information_class == performance._THREAD_POWER_THROTTLING_CLASS
        assert size == ctypes.sizeof(performance._ThreadPowerThrottlingState)
        source = ctypes.cast(
            value,
            ctypes.POINTER(performance._ThreadPowerThrottlingState),
        ).contents
        state = performance._ThreadPowerThrottlingState(
            source.Version,
            source.ControlMask,
            source.StateMask,
        )
        self.power_calls.append(state)
        self.power_state = state
        return 1


def _state_tuple(state):
    return state.Version, state.ControlMask, state.StateMask


def _use_fake_kernel32(monkeypatch, api):
    monkeypatch.setattr(performance, "IS_WINDOWS", True)
    monkeypatch.setattr(performance, "_load_kernel32", lambda: api)


def test_thread_hint_releases_qos_to_windows_and_restores_priority_when_page_build_raises(monkeypatch):
    api = _FakeKernel32()
    _use_fake_kernel32(monkeypatch, api)
    with pytest.raises(RuntimeError, match="page constructor failed"):
        with performance.temporary_interactive_thread_priority("test-page"):
            assert api.priority == performance._THREAD_PRIORITY_ABOVE_NORMAL
            assert _state_tuple(api.power_state) == (
                performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
                performance._THREAD_POWER_THROTTLING_EXECUTION_SPEED,
                0,
            )
            raise RuntimeError("page constructor failed")

    assert api.priority == 0
    assert api.priority_calls == [
        performance._THREAD_PRIORITY_ABOVE_NORMAL,
        0,
    ]
    assert len(api.power_calls) == 2
    assert _state_tuple(api.power_calls[0]) == (
        performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
        performance._THREAD_POWER_THROTTLING_EXECUTION_SPEED,
        0,
    )
    assert _state_tuple(api.power_state) == (
        performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
        0,
        0,
    )


def test_nested_thread_hints_restore_only_after_the_outer_scope(monkeypatch):
    api = _FakeKernel32()
    _use_fake_kernel32(monkeypatch, api)

    with performance.temporary_interactive_thread_priority("outer"):
        assert api.priority == performance._THREAD_PRIORITY_ABOVE_NORMAL
        with performance.temporary_interactive_thread_priority("inner"):
            assert api.priority == performance._THREAD_PRIORITY_ABOVE_NORMAL
        assert api.priority == performance._THREAD_PRIORITY_ABOVE_NORMAL
        assert _state_tuple(api.power_state) == (
            performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
            performance._THREAD_POWER_THROTTLING_EXECUTION_SPEED,
            0,
        )

    assert api.priority == 0
    assert len(api.power_calls) == 2
    assert _state_tuple(api.power_state) == (
        performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
        0,
        0,
    )
    assert api.priority_calls == [
        performance._THREAD_PRIORITY_ABOVE_NORMAL,
        0,
    ]


def test_missing_power_throttling_api_falls_back_to_thread_priority(monkeypatch):
    api = _FakeKernel32(power_api=False)
    _use_fake_kernel32(monkeypatch, api)

    with performance.temporary_interactive_thread_priority("legacy-windows"):
        assert api.priority == performance._THREAD_PRIORITY_ABOVE_NORMAL

    assert api.priority == 0


def test_existing_higher_thread_priority_is_never_lowered(monkeypatch):
    api = _FakeKernel32(priority=2)
    _use_fake_kernel32(monkeypatch, api)

    with performance.temporary_interactive_thread_priority("high-priority-thread"):
        assert api.priority == 2

    assert api.priority_calls == []
    assert api.priority == 2


def test_native_api_failure_does_not_prevent_the_page_from_loading(monkeypatch):
    api = _FakeKernel32()

    def fail_priority_query(_thread_handle):
        raise OSError("native API unavailable")

    api.GetThreadPriority = _NativeFunction(fail_priority_query)
    _use_fake_kernel32(monkeypatch, api)

    with performance.temporary_interactive_thread_priority("api-failure"):
        assert True  # The guarded page operation still runs.

    assert api.priority == 0


def test_non_windows_platform_uses_a_no_op_scope(monkeypatch):
    def unexpected_native_load():
        raise AssertionError("Windows APIs must not load on non-Windows systems")

    monkeypatch.setattr(performance, "IS_WINDOWS", False)
    monkeypatch.setattr(performance, "_load_kernel32", unexpected_native_load)

    entered = False
    with performance.temporary_interactive_thread_priority("linux"):
        entered = True

    assert entered



def test_failed_priority_request_is_non_fatal(monkeypatch):
    api = _FakeKernel32()
    api.SetThreadPriority = _NativeFunction(lambda _thread_handle, _priority: 0)
    _use_fake_kernel32(monkeypatch, api)

    with performance.temporary_interactive_thread_priority("priority-denied"):
        assert api.priority == 0

    assert api.priority_calls == []
    assert len(api.power_calls) == 2
    assert _state_tuple(api.power_state) == (
        performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
        0,
        0,
    )


@pytest.mark.skipif(not performance.IS_WINDOWS, reason="Windows native API smoke test")
def test_windows_kernel32_thread_api_bindings_are_available():
    kernel32 = performance._load_kernel32()

    assert kernel32.GetCurrentThread is not None
    assert kernel32.GetThreadPriority is not None
    assert kernel32.SetThreadPriority is not None



def test_background_thread_hint_yields_to_interactive_work_and_restores_policy(monkeypatch):
    api = _FakeKernel32()
    _use_fake_kernel32(monkeypatch, api)

    with performance.temporary_background_thread_priority("quiet-page-preload"):
        assert api.priority == performance._THREAD_PRIORITY_BELOW_NORMAL
        assert _state_tuple(api.power_state) == (
            performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
            performance._THREAD_POWER_THROTTLING_EXECUTION_SPEED,
            performance._THREAD_POWER_THROTTLING_EXECUTION_SPEED,
        )

    assert api.priority == 0
    assert api.priority_calls == [
        performance._THREAD_PRIORITY_BELOW_NORMAL,
        0,
    ]
    assert len(api.power_calls) == 2
    assert _state_tuple(api.power_state) == (
        performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
        0,
        0,
    )


def test_background_thread_hint_restores_state_when_preload_raises(monkeypatch):
    api = _FakeKernel32(priority=2)
    _use_fake_kernel32(monkeypatch, api)

    with pytest.raises(RuntimeError, match="preload failed"):
        with performance.temporary_background_thread_priority("failing-preload"):
            assert api.priority == performance._THREAD_PRIORITY_BELOW_NORMAL
            raise RuntimeError("preload failed")

    assert api.priority == 2
    assert api.priority_calls == [
        performance._THREAD_PRIORITY_BELOW_NORMAL,
        2,
    ]
    assert len(api.power_calls) == 2
    assert _state_tuple(api.power_state) == (
        performance._THREAD_POWER_THROTTLING_CURRENT_VERSION,
        0,
        0,
    )


def test_background_thread_hint_is_noop_on_non_windows(monkeypatch):
    def unexpected_native_load():
        raise AssertionError("Windows APIs must not load on non-Windows systems")

    monkeypatch.setattr(performance, "IS_WINDOWS", False)
    monkeypatch.setattr(performance, "_load_kernel32", unexpected_native_load)

    entered = False
    with performance.temporary_background_thread_priority("linux-preload"):
        entered = True

    assert entered
