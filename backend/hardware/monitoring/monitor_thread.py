"""SoAI - Hardware monitor background thread loop [backend/hardware/monitoring/monitor_thread.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import ExitStack
from threading import Thread
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.exceptions import StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.timing.monotonic import monotonic_ms
from hardware.internal_protocols import MonitoringManagerProtocol

if TYPE_CHECKING:
    from core.hardware.protocols import HardwareMonitoringScope

__all__ = ("monitoring_thread_func",)

OPERATION = "hardware.monitoring_thread"
MONITORING_RECOVERABLE_EXCEPTIONS: tuple[type[Exception], ...] = (
    *RECOVERABLE_EXCEPTIONS,
    StateError,
)


def monitoring_thread_func(manager: MonitoringManagerProtocol) -> None:
    gpu_worker = Thread(
        target=_monitor_scope, args=(manager, "gpu"), name="hardware_gpu_monitor", daemon=True
    )
    gpu_worker.start()
    try:
        _monitor_scope(manager, "host")
    finally:
        manager.monitoring_stop_event.set()
        gpu_worker.join()


def _monitor_scope(manager: MonitoringManagerProtocol, scope: HardwareMonitoringScope) -> None:
    stop_event = manager.monitoring_stop_event
    interval_ms = max(1.0, float(manager.monitoring_interval_ms))
    next_deadline_ms = monotonic_ms() + interval_ms
    with ExitStack() as native_resources:
        nvml_runtime_requested = False
        while not stop_event.is_set():
            try:
                if stop_event.wait(max(0.0, next_deadline_ms - monotonic_ms()) / 1000.0):
                    break
                if stop_event.is_set():
                    break
                if (
                    scope == "gpu"
                    and manager.nvidia_nvml_gate.nvml_available
                    and not nvml_runtime_requested
                ):
                    nvml_runtime_requested = True
                    try:
                        native_resources.enter_context(manager.nvidia_nvml_gate.runtime())
                    except StateError as exception:
                        log_handled_exception(
                            manager.logger,
                            exception,
                            message="NVML runtime retention is unavailable; using individual sessions.",
                            operation=OPERATION,
                            level="debug",
                        )
                if stop_event.is_set():
                    break
                info = manager.sync_get_system_info(
                    cache=False,
                    include_gpu_capabilities=False,
                    monitoring_scope=scope,
                )
                if stop_event.is_set():
                    break
                if scope == "gpu" and monotonic_ms() >= next_deadline_ms + interval_ms:
                    manager.monitoring_coordinator.dispatch_observation_gap(manager.main_loop)
                manager.monitoring_coordinator.dispatch_snapshot(
                    info, manager.main_loop, scope=scope
                )
            except MONITORING_RECOVERABLE_EXCEPTIONS as exception:
                if scope == "gpu" and not stop_event.is_set():
                    manager.monitoring_coordinator.dispatch_observation_gap(manager.main_loop)
                if not stop_event.is_set() and manager.logger is not None:
                    log_exception(
                        manager.logger,
                        exception,
                        message="Error in hardware monitoring thread",
                        operation=OPERATION,
                        details={"scope": scope},
                    )
            interval_ms = max(1.0, float(manager.monitoring_interval_ms))
            next_deadline_ms += interval_ms
            now_ms = monotonic_ms()
            if next_deadline_ms <= now_ms:
                next_deadline_ms += ((now_ms - next_deadline_ms) // interval_ms + 1) * interval_ms
