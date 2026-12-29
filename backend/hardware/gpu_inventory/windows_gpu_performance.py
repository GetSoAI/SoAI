"""SoAI - Physical Windows GPU engine and memory observations [backend/hardware/gpu_inventory/windows_gpu_performance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass
from threading import RLock

from core.di.validation import require_dependencies
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.hardware.gpu_identity_normalization import observed_pci_bdf_components
from core.hardware.windows_adapter_address import (
    load_windows_adapter_library,
    read_windows_adapter_address,
)
from core.hardware.windows_performance_counters import (
    WindowsRawCounter,
    read_windows_performance_counters,
)
from core.logging.trace import get_logger
from core.types.json import JSONDict
from core.validation.strings import coerce_optional_trimmed_str
from hardware.gpu_inventory.memory_metrics import bytes_to_mebibytes, memory_percent_used
from hardware.gpu_inventory.windows_adapter_metrics import enrich_windows_adapter_metrics
from hardware.vendors.intel.igcl_frequency import read_igcl_core_clock
from hardware.vendors.intel.igcl_lifetime import IgclLifetime
from hardware.vendors.intel.igcl_telemetry import IgclTelemetrySample, read_igcl_telemetry

__all__ = ("WindowsGpuPerformance", "WindowsGpuPerformanceDependencies")

LOGGER_NAME = "SoAI.hardware.gpu_inventory.windows_gpu_performance"
OPERATION_HARDWARE_WINDOWS_GPU_PERFORMANCE_ACQUIRE = "hardware.windows_gpu_performance.acquire"
ENGINE_PATH = r"\GPU Engine(*)\Running Time"
DEDICATED_PATH = r"\GPU Adapter Memory(*)\Dedicated Usage"
SHARED_PATH = r"\GPU Adapter Memory(*)\Shared Usage"
INSTANCE_PATTERN = r"(?:pid_[0-9]+_)?luid_0x([0-9a-fA-F]{8})_0x([0-9a-fA-F]{8})_phys_([0-9]+)(?:_eng_([0-9]+)_engtype_[^\x00]*)?"
NATIVE_FAILURES: tuple[type[Exception], ...] = (
    StateError,
    ValidationError,
    OSError,
    AttributeError,
    ctypes.ArgumentError,
    *RECOVERABLE_EXCEPTIONS,
)


@dataclass(frozen=True, slots=True)
class WindowsGpuPerformanceDependencies:
    igcl_lifetime: IgclLifetime
    counter_reader: Callable[[tuple[str, ...]], dict[str, tuple[WindowsRawCounter, ...]]] = (
        read_windows_performance_counters
    )
    adapter_library_loader: Callable[[], ctypes.CDLL | None] = load_windows_adapter_library

    def __post_init__(self) -> None:
        require_dependencies(
            owner="WindowsGpuPerformanceDependencies",
            igcl_lifetime=self.igcl_lifetime,
            counter_reader=self.counter_reader,
            adapter_library_loader=self.adapter_library_loader,
        )


class WindowsGpuPerformance:
    def __init__(self, dependencies: WindowsGpuPerformanceDependencies) -> None:
        require_dependencies(owner="WindowsGpuPerformance", dependencies=dependencies)
        self.dependencies = dependencies
        self._previous: dict[str, WindowsRawCounter] = {}
        self._previous_intel: dict[tuple[str, str], IgclTelemetrySample] = {}
        self._lock = RLock()

    def enrich(self, gpus: list[JSONDict]) -> None:
        if not gpus:
            with self._lock:
                self._previous = {}
                self._previous_intel = {}
            return
        with self._lock:
            adapters = _physical_adapter_index(gpus)
            self._enrich_intel(adapters)
            _enrich_intel_core_clocks(adapters)
            try:
                library = self.dependencies.adapter_library_loader()
                if library is None:
                    self._previous = {}
                    return
                enrich_windows_adapter_metrics(adapters, library)
                counters = self.dependencies.counter_reader(
                    (ENGINE_PATH, DEDICATED_PATH, SHARED_PATH)
                )
                engines = counters.get(ENGINE_PATH, ())
                observations = self._physical_observations(counters, library)
                for address, values in observations.items():
                    candidates = adapters.get(address, [])
                    if len(candidates) != 1:
                        continue
                    gpu = candidates[0]
                    utilization = values.get("utilization")
                    if gpu.get("utilization") is None and utilization is not None:
                        gpu["utilization"] = utilization
                        gpu["telemetry_available"] = True
                        gpu["telemetry_unavailable_reason"] = None
                    dedicated = values.get("dedicated")
                    shared = values.get("shared")
                    if isinstance(dedicated, int):
                        gpu["memory_dedicated_used_mb"] = bytes_to_mebibytes(dedicated)
                        if gpu.get("memory_used_mb") is None:
                            gpu["memory_used_bytes"] = dedicated
                            gpu["memory_used_mb"] = bytes_to_mebibytes(dedicated)
                            total = gpu.get("memory_total_bytes")
                            if (
                                isinstance(total, int)
                                and not isinstance(total, bool)
                                and 0 < total
                                and dedicated <= total
                            ):
                                gpu["percent_used"] = memory_percent_used(dedicated, total)
                    if isinstance(shared, int):
                        gpu["memory_shared_used_mb"] = bytes_to_mebibytes(shared)
                self._previous = {counter.name: counter for counter in engines}
            except NATIVE_FAILURES as exception:
                self._previous = {}
                log_handled_exception(
                    get_logger(LOGGER_NAME),
                    exception,
                    message="Optional Windows GPU performance acquisition unavailable.",
                    operation=OPERATION_HARDWARE_WINDOWS_GPU_PERFORMANCE_ACQUIRE,
                    level="trace",
                )

    def _enrich_intel(self, adapters: dict[tuple[int, int, int], list[JSONDict]]) -> None:
        current: dict[tuple[str, str], IgclTelemetrySample] = {}
        for candidates in adapters.values():
            if len(candidates) != 1:
                continue
            gpu = candidates[0]
            pci_bdf = gpu.get("pci_bdf_full")
            if gpu.get("type") != "intel" or not isinstance(pci_bdf, str):
                continue
            try:
                self.dependencies.igcl_lifetime.retain(pci_bdf)
                sample = read_igcl_telemetry(pci_bdf)
                device_id = coerce_optional_trimmed_str(gpu.get("device_id"))
                previous = (
                    self._previous_intel.get((device_id, pci_bdf))
                    if device_id is not None
                    else None
                )
                metrics = sample.observed_metrics(previous)
                if device_id is not None:
                    current[(device_id, pci_bdf)] = sample
                for field, value in metrics.items():
                    if gpu.get(field) is None:
                        gpu[field] = value
                        gpu["telemetry_available"] = True
                        gpu["telemetry_unavailable_reason"] = None
            except NATIVE_FAILURES as exception:
                log_handled_exception(
                    get_logger(LOGGER_NAME),
                    exception,
                    message="Optional Intel Windows sensor snapshot is unavailable.",
                    operation=OPERATION_HARDWARE_WINDOWS_GPU_PERFORMANCE_ACQUIRE,
                    level="trace",
                )
        self._previous_intel = current

    def shutdown(self) -> None:
        with self._lock:
            self.dependencies.igcl_lifetime.shutdown()
            self._previous_intel = {}
            self._previous = {}

    def start(self) -> None:
        with self._lock:
            self.dependencies.igcl_lifetime.start()

    def _physical_observations(
        self, counters: dict[str, tuple[WindowsRawCounter, ...]], library: ctypes.CDLL
    ) -> dict[tuple[int, int, int], dict[str, int | float]]:
        groups: dict[bytes, dict[str, list[WindowsRawCounter]]] = {}
        excluded: set[bytes] = set()
        for path, rows in counters.items():
            for counter in rows:
                match = re.fullmatch(INSTANCE_PATTERN, counter.name)
                if match is None:
                    raise ValidationError("Windows GPU counter instance has an invalid identity.")
                luid = struct.pack("<II", int(match[2], 16), int(match[1], 16))
                if int(match[3]) != 0:
                    excluded.add(luid)
                if luid not in groups:
                    groups[luid] = {}
                if path not in groups[luid]:
                    groups[luid][path] = []
                groups[luid][path].append(counter)
        observations: dict[tuple[int, int, int], dict[str, int | float]] = {}
        addresses: set[tuple[int, int, int]] = set()
        for luid, paths in groups.items():
            if luid in excluded:
                continue
            address = read_windows_adapter_address(library, luid)
            if address is None:
                continue
            if address in addresses:
                raise ValidationError("Windows GPU counter LUIDs map to an ambiguous PCI address.")
            addresses.add(address)
            values: dict[str, int | float] = {}
            for path, field in ((DEDICATED_PATH, "dedicated"), (SHARED_PATH, "shared")):
                memory_rows = paths.get(path, [])
                if len(memory_rows) == 1:
                    values[field] = memory_rows[0].value
            utilization = self._utilization(paths.get(ENGINE_PATH, []), luid)
            if utilization is not None:
                values["utilization"] = utilization
            if read_windows_adapter_address(library, luid) != address:
                raise StateError(
                    "Windows GPU counter physical relation changed during acquisition."
                )
            observations[address] = values
        return observations

    def _utilization(self, rows: list[WindowsRawCounter], luid: bytes) -> float | None:
        previous = {
            name: counter
            for name, counter in self._previous.items()
            if (match := re.fullmatch(INSTANCE_PATTERN, name)) is not None
            and struct.pack("<II", int(match[2], 16), int(match[1], 16)) == luid
        }
        if not rows or set(previous) != {counter.name for counter in rows}:
            return None
        engines: dict[str, float] = {}
        for counter in rows:
            before = previous[counter.name]
            elapsed = counter.timestamp_100ns - before.timestamp_100ns
            running = counter.value - before.value
            match = re.fullmatch(INSTANCE_PATTERN, counter.name)
            if match is None or match[4] is None or not 0 < elapsed <= 300_000_000 or running < 0:
                return None
            engines[match[4]] = engines.get(match[4], 0.0) + 100.0 * running / elapsed
        return min(100.0, max(engines.values())) if engines else None


def _physical_adapter_index(gpus: list[JSONDict]) -> dict[tuple[int, int, int], list[JSONDict]]:
    by_address: dict[tuple[int, int, int], list[JSONDict]] = {}
    for gpu in gpus:
        pci = gpu.get("pci_bdf_full")
        components = observed_pci_bdf_components(pci) if isinstance(pci, str) else None
        if components is not None and components[3] is not None:
            address = (components[1], components[2], components[3])
            if address not in by_address:
                by_address[address] = []
            by_address[address].append(gpu)
    return by_address


def _enrich_intel_core_clocks(adapters: dict[tuple[int, int, int], list[JSONDict]]) -> None:
    for candidates in adapters.values():
        if len(candidates) != 1:
            continue
        gpu = candidates[0]
        pci_bdf = gpu.get("pci_bdf_full")
        if (
            gpu.get("type") != "intel"
            or gpu.get("core_clock_mhz") is not None
            or not isinstance(pci_bdf, str)
        ):
            continue
        try:
            clock = read_igcl_core_clock(pci_bdf)
        except NATIVE_FAILURES as exception:
            log_handled_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Optional Intel Windows core clock is unavailable.",
                operation=OPERATION_HARDWARE_WINDOWS_GPU_PERFORMANCE_ACQUIRE,
                level="trace",
            )
        else:
            if clock is not None:
                gpu["core_clock_mhz"] = clock
                gpu["telemetry_available"] = True
                gpu["telemetry_unavailable_reason"] = None
