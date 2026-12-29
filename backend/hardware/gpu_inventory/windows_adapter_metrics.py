"""SoAI - Physical Windows kernel GPU sensor and capacity projection [backend/hardware/gpu_inventory/windows_adapter_metrics.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.hardware.windows_adapter_address import (
    WindowsAdapterObservation,
    read_windows_adapter_roster,
)
from core.logging.trace import get_logger
from core.types.json import JSONDict
from hardware.gpu_inventory.memory_metrics import bytes_to_mebibytes

__all__ = ("enrich_windows_adapter_metrics",)

LOGGER_NAME = "SoAI.hardware.gpu_inventory.windows_adapter_metrics"
OPERATION = "hardware.windows_adapter_metrics.acquire"
NATIVE_ADAPTER_FAILURES: tuple[type[Exception], ...] = (
    StateError,
    ValidationError,
    OSError,
    AttributeError,
    ctypes.ArgumentError,
    *RECOVERABLE_EXCEPTIONS,
)


def enrich_windows_adapter_metrics(
    adapters: dict[tuple[int, int, int], list[JSONDict]], library: ctypes.CDLL
) -> None:
    if not any(
        gpu.get(field) is None
        for candidates in adapters.values()
        if len(candidates) == 1
        for gpu in candidates
        for field in ("memory_total_mb", "temperature", "mem_clock_mhz", "fan_speed_rpm")
    ):
        return
    try:
        roster = read_windows_adapter_roster(library)
    except NATIVE_ADAPTER_FAILURES as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Optional Windows GPU adapter properties are unavailable.",
            operation=OPERATION,
            level="trace",
        )
        return
    for native in roster:
        if sum(peer.address == native.address for peer in roster) != 1:
            continue
        candidates = adapters.get(native.address, [])
        if len(candidates) == 1:
            _apply_adapter_properties(candidates[0], native)


def _apply_adapter_properties(gpu: JSONDict, native: WindowsAdapterObservation) -> None:
    capacity = native.dedicated_bytes
    if capacity is not None and gpu.get("memory_total_mb") is None:
        gpu.update(
            {
                "memory_total_mb": bytes_to_mebibytes(capacity),
                "memory_total_bytes": capacity,
                "memory_total_source": "d3dkmt.DedicatedVideoMemorySize",
                "memory_total_unit": "bytes",
                "memory_total_reported_value": capacity,
            }
        )
        gpu.pop("memory_total_unavailable_reason", None)
    temperature = native.temperature_deci_celsius
    memory_clock = native.memory_clock_hz
    observed = False
    if temperature is not None and gpu.get("temperature") is None:
        gpu["temperature"] = temperature / 10
        observed = True
    if memory_clock is not None and memory_clock >= 1_000_000 and gpu.get("mem_clock_mhz") is None:
        gpu["mem_clock_mhz"] = memory_clock / 1_000_000
        observed = True
    if native.fan_speed_rpm is not None and gpu.get("fan_speed_rpm") is None:
        gpu["fan_speed_rpm"] = native.fan_speed_rpm
        observed = True
    if observed:
        gpu["telemetry_available"] = True
        gpu["telemetry_unavailable_reason"] = None
