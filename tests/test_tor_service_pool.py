from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from torproxy.health import TorProbeResult
from torproxy.service_pool import TorServicePool, TorServicePoolError
from torproxy.tor_manager import TorSettings


class FakeManager:
    def __init__(self, settings):
        self.settings = settings
        self.state = "stopped"
        self.process = None

    def start(self):
        self.state = "ready"

    def stop(self):
        self.state = "stopped"


def _settings(tmp_path: Path, socks: int = 21050, control: int = 21051, dns: int | None = None):
    return TorSettings(
        executable=tmp_path / "tor.exe",
        socks_port=socks,
        control_port=control,
        dns_port=dns,
    )


def _pool(
    tmp_path: Path,
    *,
    manager_factory=FakeManager,
    reserved_ports=(),
    reserved_paths=(),
    max_workers=4,
    health_probe=None,
    health_interval=0,
):
    directories = SimpleNamespace(data=tmp_path / "app-data", logs=tmp_path / "app-logs")
    return TorServicePool(
        manager_factory=manager_factory,
        reserved_ports=reserved_ports,
        reserved_paths=reserved_paths,
        max_workers=max_workers,
        directories=directories,
        health_probe=health_probe or (
            lambda _port, timeout=8.0: TorProbeResult(
                True, latency_ms=42.0, verified_tor=True
            )
        ),
        health_interval=health_interval,
    )


def test_registered_services_receive_unique_directories_and_logs(tmp_path):
    pool = _pool(tmp_path)
    pool.register("personal", _settings(tmp_path, 21050, 21051, 21052))
    pool.register("work", _settings(tmp_path, 21150, 21151, 21152))

    personal = pool.settings_for("personal")
    work = pool.settings_for("work")

    assert personal.data_directory != work.data_directory
    assert personal.log_path != work.log_path
    assert personal.data_directory.name == "personal"
    assert work.data_directory.name == "work"


def test_listener_ports_are_reserved_across_services(tmp_path):
    pool = _pool(tmp_path)
    pool.register("one", _settings(tmp_path, 21050, 21051))

    with pytest.raises(TorServicePoolError, match="reuses listener port"):
        pool.register("two", _settings(tmp_path, 21051, 21052))


def test_reserved_application_ports_are_rejected(tmp_path):
    pool = _pool(tmp_path, reserved_ports=(10818,))

    with pytest.raises(TorServicePoolError, match="reserved application listener"):
        pool.register("one", _settings(tmp_path, 10818, 21051))


def test_overlapping_data_directories_are_rejected(tmp_path):
    pool = _pool(tmp_path)
    first = _settings(tmp_path)
    first = TorSettings(
        executable=first.executable,
        socks_port=21050,
        control_port=21051,
        data_directory=tmp_path / "shared-state",
    )
    pool.register("one", first)
    second = TorSettings(
        executable=tmp_path / "tor.exe",
        socks_port=21150,
        control_port=21151,
        data_directory=tmp_path / "shared-state" / "nested",
    )

    with pytest.raises(TorServicePoolError, match="overlaps"):
        pool.register("two", second)


def test_all_services_start_concurrently(tmp_path):
    barrier = threading.Barrier(3)
    active_lock = threading.Lock()
    active = 0
    peak_active = 0

    class ConcurrentManager(FakeManager):
        def start(self):
            nonlocal active, peak_active
            with active_lock:
                active += 1
                peak_active = max(peak_active, active)
            try:
                barrier.wait(timeout=3)
                self.state = "ready"
            finally:
                with active_lock:
                    active -= 1

    pool = _pool(tmp_path, manager_factory=ConcurrentManager, max_workers=3)
    for index in range(3):
        pool.register(f"service-{index}", _settings(tmp_path, 22000 + index * 10, 22001 + index * 10))

    results = pool.start_all()

    assert results == {"service-0": None, "service-1": None, "service-2": None}
    assert peak_active == 3
    assert all(item["state"] == "ready" for item in pool.status().values())


def test_all_services_stop_concurrently(tmp_path):
    barrier = threading.Barrier(3)
    active_lock = threading.Lock()
    active = 0
    peak_active = 0

    class ConcurrentStopManager(FakeManager):
        def stop(self):
            nonlocal active, peak_active
            if self.state == "stopped":
                return
            with active_lock:
                active += 1
                peak_active = max(peak_active, active)
            try:
                barrier.wait(timeout=3)
                self.state = "stopped"
            finally:
                with active_lock:
                    active -= 1

    pool = _pool(tmp_path, manager_factory=ConcurrentStopManager, max_workers=3)
    for index in range(3):
        manager = pool.register(
            f"service-{index}",
            _settings(tmp_path, 22500 + index * 10, 22501 + index * 10),
        )
        manager.state = "ready"

    results = pool.stop_all()

    assert results == {"service-0": None, "service-1": None, "service-2": None}
    assert peak_active == 3
    assert all(item["state"] == "stopped" for item in pool.status().values())


def test_stop_all_isolates_failures_per_service(tmp_path):
    class OneFailingManager(FakeManager):
        def stop(self):
            if self.settings.socks_port == 23050:
                raise RuntimeError("synthetic stop failure")
            self.state = "stopped"

    pool = _pool(tmp_path, manager_factory=OneFailingManager, max_workers=2)
    pool.register("first", _settings(tmp_path, 23050, 23051))
    pool.register("second", _settings(tmp_path, 23150, 23151))
    pool.get("first").state = "ready"
    pool.get("second").state = "ready"

    results = pool.stop_all()

    assert results["first"].startswith("TorServicePoolError: Tor service 'first' did not stop cleanly: synthetic stop failure")
    assert results["second"] is None


def test_active_service_cannot_be_unregistered_until_stopped(tmp_path):
    pool = _pool(tmp_path)
    manager = pool.register("active", _settings(tmp_path))
    manager.state = "ready"

    with pytest.raises(TorServicePoolError, match="still active"):
        pool.unregister("active")

    pool.stop_service("active")
    pool.unregister("active")
    assert pool.service_ids == ()


def test_service_ids_reject_path_traversal_and_unsafe_characters(tmp_path):
    pool = _pool(tmp_path)

    with pytest.raises(TorServicePoolError, match="Service IDs"):
        pool.register("../escape", _settings(tmp_path))


def test_a_service_log_file_must_be_outside_its_own_data_directory(tmp_path):
    pool = _pool(tmp_path)
    settings = TorSettings(
        executable=tmp_path / "tor.exe",
        socks_port=24050,
        control_port=24051,
        data_directory=tmp_path / "state",
        log_path=tmp_path / "state" / "tor.log",
    )

    with pytest.raises(TorServicePoolError, match="log file outside its DataDirectory"):
        pool.register("one", settings)


def test_service_cannot_be_unregistered_while_its_data_lock_is_held(tmp_path):
    pool = _pool(tmp_path)
    manager = pool.register("locked", _settings(tmp_path))
    manager._data_directory_lock_handle = object()

    with pytest.raises(TorServicePoolError, match="still active"):
        pool.unregister("locked")


def test_service_pool_worker_limit_can_be_updated_safely(tmp_path):
    pool = _pool(tmp_path, max_workers=2)

    assert pool.max_workers == 2
    pool.set_max_workers(7)
    assert pool.max_workers == 7

    with pytest.raises(TorServicePoolError, match="between 1 and 8"):
        pool.set_max_workers(9)


def test_service_pool_worker_limit_cannot_change_during_an_operation(tmp_path):
    pool = _pool(tmp_path)
    pool.register("active", _settings(tmp_path))
    pool._services["active"].active_calls = 1

    with pytest.raises(TorServicePoolError, match="operation is running"):
        pool.set_max_workers(2)


def test_service_data_directories_cannot_overlap_primary_tor_paths(tmp_path):
    primary_state = tmp_path / "primary-tor-state"
    pool = _pool(tmp_path, reserved_paths=(primary_state,))
    settings = TorSettings(
        executable=tmp_path / "tor.exe",
        socks_port=25050,
        control_port=25051,
        data_directory=primary_state / "nested-profile",
    )

    with pytest.raises(TorServicePoolError, match="reserved primary Tor state or log path"):
        pool.register("unsafe", settings)




def test_exited_tor_process_is_reported_and_reconciled_before_health_recheck(tmp_path):
    class Process:
        exit_code = None

        def poll(self):
            return self.exit_code

    class CrashableManager(FakeManager):
        def __init__(self, settings):
            super().__init__(settings)
            self.process = Process()
            self.stop_calls = 0

        def start(self):
            self.state = "ready"
            self.process.exit_code = None

        def stop(self):
            self.stop_calls += 1
            self.state = "stopped"
            self.process = None

    pool = _pool(tmp_path, manager_factory=CrashableManager, health_interval=0)
    manager = pool.register("crashable", _settings(tmp_path, 26250, 26251))
    pool.start_service("crashable")
    assert pool.status("crashable")["network_healthy"] is True

    manager.process.exit_code = 137
    # State alone can still say READY, but status must not call a dead child ready.
    assert pool.status("crashable")["state"] == "failed"

    entry = pool._services["crashable"]
    assert entry.start_lock.acquire(blocking=False)
    try:
        pool._reconcile_exited_services()
        assert manager.stop_calls == 0
        assert pool.status("crashable")["state"] == "failed"
    finally:
        entry.start_lock.release()

    pool._probe_running_services()
    status = pool.status("crashable")
    assert status["state"] == "stopped"
    assert status["network_healthy"] is False
    assert status["network_health"] == "stopped"
    assert "exit code 137" in status["last_health_error"]
    assert manager.stop_calls == 1
    pool.close()

def test_independent_service_requires_real_tor_egress_health_and_recovers_after_two_failures(tmp_path):
    outcomes = iter([
        TorProbeResult(True, latency_ms=60.0, verified_tor=True),
        TorProbeResult(False, detail="Tor Check unreachable"),
        TorProbeResult(False, detail="Tor Check unreachable"),
        TorProbeResult(True, latency_ms=45.0, verified_tor=True),
    ])
    pool = _pool(
        tmp_path,
        health_probe=lambda _port, timeout=8.0: next(outcomes),
        health_interval=0,
    )
    pool.register("personal", _settings(tmp_path, 26050, 26051))

    pool.start_service("personal")
    status = pool.status("personal")
    assert status["state"] == "ready"
    assert status["network_healthy"] is True
    assert status["network_health"] == "healthy"
    assert status["latency_ms"] == 60.0

    pool._probe_running_services()
    status = pool.status("personal")
    assert status["network_healthy"] is True
    assert status["network_health"] == "degraded"
    assert status["verified_tor"] is False
    assert status["consecutive_health_failures"] == 1

    pool._probe_running_services()
    status = pool.status("personal")
    assert status["network_healthy"] is False
    assert status["network_health"] == "unhealthy"
    assert status["consecutive_health_failures"] == 2
    assert status["last_health_error"] == "Tor Check unreachable"

    pool._probe_running_services()
    status = pool.status("personal")
    assert status["network_healthy"] is True
    assert status["network_health"] == "healthy"
    assert status["consecutive_health_failures"] == 0

    pool.stop_service("personal")
    assert pool.status("personal")["network_health"] == "stopped"
    pool.close()


def test_isolated_service_health_monitor_can_be_closed_without_stopping_service_pool(tmp_path):
    pool = _pool(tmp_path, health_interval=3600)
    pool.register("work", _settings(tmp_path, 26150, 26151))
    pool.start_service("work")
    thread = pool._health_thread

    assert thread is not None and thread.is_alive()
    pool.close()
    assert not thread.is_alive()
    assert pool.status("work")["state"] == "ready"
    pool.stop_service("work")



def test_stop_invalidates_a_queued_start_generation_and_allows_a_fresh_retry(tmp_path):
    class CountingManager(FakeManager):
        def __init__(self, settings):
            super().__init__(settings)
            self.start_calls = 0
            self.stop_calls = 0

        def start(self):
            self.start_calls += 1
            self.state = "ready"

        def stop(self):
            self.stop_calls += 1
            self.state = "stopped"

    pool = _pool(tmp_path, manager_factory=CountingManager)
    manager = pool.register("queued", _settings(tmp_path, 27150, 27151))
    queued_generation = pool.start_request_generation("queued")

    # Stop can finish before the Start QRunnable has been scheduled.
    pool.stop_service("queued")
    assert pool.status("queued")["state"] == "stopped"

    with pytest.raises(TorServicePoolError, match="cancelled by a newer Stop request") as caught:
        pool.start_service("queued", expected_generation=queued_generation)

    assert getattr(caught.value, "expected_cancellation", False) is True
    assert manager.start_calls == 0
    assert manager.state == "stopped"

    # Start all must honor a token captured by the UI before its worker queues.
    all_results = pool.start_all(expected_generations={"queued": queued_generation})
    assert all_results["queued"].startswith("Cancelled:")
    assert manager.start_calls == 0

    # A new user request gets the new generation and can start normally.
    fresh_generation = pool.start_request_generation("queued")
    pool.start_service("queued", expected_generation=fresh_generation)
    assert manager.start_calls == 1
    assert pool.status("queued")["state"] == "ready"
    pool.stop_service("queued")
    pool.unregister("queued")
    assert pool.service_ids == ()


def test_stop_service_cancels_a_start_that_is_still_bootstrapping(tmp_path):
    entered_start = threading.Event()
    cancellation_observed = threading.Event()

    class CancellableManager(FakeManager):
        def start(self):
            self.state = "starting"
            entered_start.set()
            assert self._start_cancel_event.wait(timeout=3), "Stop did not signal startup cancellation"
            cancellation_observed.set()
            self.state = "stopped"
            raise RuntimeError("startup cancelled")

        def stop(self):
            self._start_cancel_event.set()
            self.state = "stopped"

    pool = _pool(tmp_path, manager_factory=CancellableManager)
    manager = pool.register("interruptible", _settings(tmp_path, 27050, 27051))
    start_errors = []

    def start_service():
        try:
            pool.start_service("interruptible")
        except Exception as exc:
            start_errors.append(exc)

    starter = threading.Thread(target=start_service)
    starter.start()
    assert entered_start.wait(timeout=2)

    # Stop must run concurrently with start(), signal it and then reconcile
    # under the entry's start lock before returning.
    pool.stop_service("interruptible")
    starter.join(timeout=3)

    assert not starter.is_alive()
    assert cancellation_observed.is_set()
    assert start_errors
    assert manager.state == "stopped"
    assert pool.status("interruptible")["state"] == "stopped"
    assert pool._services["interruptible"].stopping is False
    pool.close()


def test_force_stop_escalates_an_in_progress_graceful_stop(tmp_path):
    graceful_stop_entered = threading.Event()
    force_stop_requested = threading.Event()

    class EscalatableManager(FakeManager):
        def stop(self):
            if self.state != "stopped":
                graceful_stop_entered.set()
                if not force_stop_requested.wait(timeout=3):
                    raise RuntimeError("graceful stop did not finish")
            self.state = "stopped"

        def force_stop(self):
            force_stop_requested.set()
            self.state = "stopped"

    pool = _pool(tmp_path, manager_factory=EscalatableManager)
    manager = pool.register("escalatable", _settings(tmp_path, 27150, 27151))
    manager.state = "ready"
    stop_errors = []

    def stop_service():
        try:
            pool.stop_service("escalatable")
        except Exception as exc:
            stop_errors.append(exc)

    stopper = threading.Thread(target=stop_service)
    stopper.start()
    assert graceful_stop_entered.wait(timeout=2)

    pool.force_stop_service("escalatable")
    stopper.join(timeout=3)

    assert not stopper.is_alive()
    assert not stop_errors
    assert force_stop_requested.is_set()
    assert manager.state == "stopped"
    entry = pool._services["escalatable"]
    assert entry.stop_calls == 0
    assert entry.stopping is False
    assert entry.active_calls == 0
    pool.close()


def test_stop_all_escalates_a_service_already_being_stopped(tmp_path):
    graceful_stop_entered = threading.Event()
    force_stop_requested = threading.Event()

    class EscalatableManager(FakeManager):
        def stop(self):
            if self.state != "stopped":
                graceful_stop_entered.set()
                if not force_stop_requested.wait(timeout=3):
                    raise RuntimeError("graceful stop did not finish")
            self.state = "stopped"

        def force_stop(self):
            force_stop_requested.set()
            self.state = "stopped"

    pool = _pool(tmp_path, manager_factory=EscalatableManager)
    manager = pool.register("exit-race", _settings(tmp_path, 27250, 27251))
    manager.state = "ready"
    stop_errors = []

    def stop_service():
        try:
            pool.stop_service("exit-race")
        except Exception as exc:
            stop_errors.append(exc)

    stopper = threading.Thread(target=stop_service)
    stopper.start()
    assert graceful_stop_entered.wait(timeout=2)

    result = pool.stop_all()
    stopper.join(timeout=3)

    assert result == {"exit-race": None}
    assert not stopper.is_alive()
    assert not stop_errors
    assert force_stop_requested.is_set()
    assert pool.status("exit-race")["state"] == "stopped"
    entry = pool._services["exit-race"]
    assert entry.stopping is False
    assert entry.active_calls == 0
    pool.close()



def test_independent_profile_distinguishes_reachable_unverified_from_tor_verified(tmp_path):
    from torproxy.health import TorProbeResult

    results = iter((
        TorProbeResult(
            True,
            latency_ms=84.0,
            detail="Tor Check was unavailable; independent probes succeeded.",
            verified_tor=False,
        ),
        TorProbeResult(
            True,
            latency_ms=72.0,
            detail="Tor Check confirmed Tor.",
            verified_tor=True,
        ),
    ))
    pool = _pool(
        tmp_path,
        health_probe=lambda _port, timeout=8.0: next(results),
        health_interval=0,
    )
    pool.register("separate", _settings(tmp_path, 21450, 21451, 21452))
    try:
        pool.start_service("separate")
        first = pool.status("separate")
        assert first["network_healthy"] is True
        assert first["network_health"] == "reachable_unverified"
        assert first["verified_tor"] is False

        pool._apply_health_result(
            "separate",
            pool._services["separate"],
            next(results),
        )
        second = pool.status("separate")
        assert second["network_healthy"] is True
        assert second["network_health"] == "healthy"
        assert second["verified_tor"] is True
    finally:
        pool.stop_service("separate")
        pool.close()



def test_verified_previous_session_process_is_reported_as_orphaned_and_can_be_stopped(tmp_path):
    class OrphanManager(FakeManager):
        def __init__(self, settings):
            super().__init__(settings)
            self.orphaned = True

        def process_identity_snapshot(self):
            return {
                "pid": 43210 if self.orphaned else None,
                "alive": self.orphaned,
                "verified": self.orphaned,
            }

        def stop(self):
            self.orphaned = False
            super().stop()

    pool = _pool(tmp_path, manager_factory=OrphanManager, health_interval=0)
    pool.register("leftover", _settings(tmp_path, 21250, 21251))
    status = pool.status()["leftover"]

    assert status["state"] == "orphaned"
    assert status["pid"] == 43210
    assert status["process_alive"] is True
    assert status["process_identity_verified"] is True
    assert status["network_healthy"] is False
    with pytest.raises(TorServicePoolError, match="still active"):
        pool.unregister("leftover")

    pool.stop_service("leftover")
    reconciled = pool.status()["leftover"]
    assert reconciled["state"] == "stopped"
    assert reconciled["process_alive"] is False
    pool.unregister("leftover")
    pool.close()



def test_health_monitor_close_retains_reference_until_thread_exits(tmp_path, monkeypatch):
    pool = _pool(tmp_path, health_interval=0.01)
    entered = threading.Event()
    release = threading.Event()

    def blocked_probe():
        entered.set()
        assert release.wait(timeout=3)

    monkeypatch.setattr(pool, "_probe_running_services", blocked_probe)
    pool._ensure_health_monitor()
    monitor = pool._health_thread
    assert monitor is not None
    assert entered.wait(timeout=2)

    with pytest.raises(TorServicePoolError, match="reference was retained"):
        pool.close(timeout=0.05)
    assert pool._health_thread is monitor
    assert monitor.is_alive()

    release.set()
    monitor.join(timeout=2)
    assert not monitor.is_alive()
    pool.close(timeout=1)
    assert pool._health_thread is None

    pool._ensure_health_monitor()
    replacement = pool._health_thread
    assert replacement is not None and replacement is not monitor
    pool.close(timeout=2)
