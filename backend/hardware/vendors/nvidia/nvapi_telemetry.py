"""SoAI - Physically matched Windows NVIDIA sensors missing from NVML [backend/hardware/vendors/nvidia/nvapi_telemetry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.hardware.gpu_physical_identity import GPUPhysicalDevice
from core.hardware.gpu_physical_observations import (
    read_gpu_pci_observations,
    read_gpu_physical_identity,
)
from core.types.json import JSONDict
from hardware.vendors.nvidia.nvapi_function_acquisition import resolve_nvapi_function
from hardware.vendors.nvidia.nvapi_physical_binding import (
    NvApiBoundDevice,
    bind_nvapi_physical_devices,
)
from hardware.vendors.nvidia.nvapi_sensor_types import (
    NvApiClockFrequencies,
    NvApiDynamicPstates,
    NvApiThermalSettings,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.hardware.protocols import NvmlGateProtocol

__all__ = ("enrich_nvapi_sensors",)

OPERATION_HARDWARE_NVIDIA_NVAPI_TELEMETRY = "hardware.nvidia.nvapi_telemetry.sensors"

_CLOCK_DOMAINS = (("core_clock_mhz", 0), ("mem_clock_mhz", 4))
_GPU_THERMAL_TARGET = 1
_ALL_THERMAL_TARGETS = 15


def enrich_nvapi_sensors(gpus: list[JSONDict], gate: NvmlGateProtocol) -> None:
    if not gpus or not gate.runtime_platform.is_windows:
        return
    if all(
        gpu.get(field) is not None
        for gpu in gpus
        for field in ("utilization", "temperature", "core_clock_mhz", "mem_clock_mhz")
    ):
        return
    failures: tuple[type[Exception], ...] = (
        StateError,
        ValidationError,
        ctypes.ArgumentError,
        *RECOVERABLE_EXCEPTIONS,
    )
    try:
        query = gate.nvapi_support.native_query_interface
        if query is None:
            return
        enumerate_gpus = resolve_nvapi_function("NvAPI_EnumPhysicalGPUs", query_interface=query)
        read_bus = resolve_nvapi_function("NvAPI_GPU_GetBusId", query_interface=query)
        if enumerate_gpus is None or read_bus is None:
            return
        devices: list[GPUPhysicalDevice] = []
        for gpu in gpus:
            identity = read_gpu_physical_identity(gpu)
            device_id = gpu.get("device_id")
            if identity is None or not isinstance(device_id, str):
                raise StateError("NvAPI sensor inventory requires observed physical identities.")
            devices.append(
                GPUPhysicalDevice(
                    device_id, "nvidia", identity, None, None, tuple(read_gpu_pci_observations(gpu))
                )
            )
        bound = bind_nvapi_physical_devices(
            tuple(devices), enumerate_gpus=enumerate_gpus, read_bus=read_bus
        )
        samples: list[JSONDict] = []
        for gpu, device in zip(gpus, bound, strict=True):
            sample: JSONDict = {}
            if gpu.get("utilization") is None:
                sample.update(_read_utilization(device, query, gate))
            if gpu.get("temperature") is None:
                sample.update(_read_temperature(device, query, gate))
            if gpu.get("core_clock_mhz") is None or gpu.get("mem_clock_mhz") is None:
                sample.update(_read_clocks(device, query, gate))
            samples.append(sample)
        current = bind_nvapi_physical_devices(
            tuple(devices), enumerate_gpus=enumerate_gpus, read_bus=read_bus
        )
        if tuple((row.device, row.handle.value) for row in current) != tuple(
            (row.device, row.handle.value) for row in bound
        ):
            raise StateError("NvAPI physical handles changed during sensor acquisition.")
        for gpu, sample in zip(gpus, samples, strict=True):
            gpu.update({field: value for field, value in sample.items() if gpu.get(field) is None})
    except failures as exception:
        log_handled_exception(
            gate.logger,
            exception,
            message="Optional NvAPI GPU sensor acquisition unavailable.",
            operation=OPERATION_HARDWARE_NVIDIA_NVAPI_TELEMETRY,
            level="trace",
        )


def _read_utilization(
    device: NvApiBoundDevice, query: Callable[[int], int | None], gate: NvmlGateProtocol
) -> JSONDict:
    getter = resolve_nvapi_function("NvAPI_GPU_GetDynamicPstatesInfoEx", query_interface=query)
    output = NvApiDynamicPstates()
    version = ctypes.sizeof(NvApiDynamicPstates) | (1 << 16)
    output.version = version
    if getter is None or not _succeeded(
        getter(device.handle, ctypes.pointer(output)), "utilization", device, gate
    ):
        return {}
    domain = output.utilization[0]
    if output.version != version or domain.present not in (0, 1) or domain.percentage > 100:
        return _reject_response("utilization", device, gate)
    return {"utilization": domain.percentage} if domain.present == 1 else {}


def _read_temperature(
    device: NvApiBoundDevice, query: Callable[[int], int | None], gate: NvmlGateProtocol
) -> JSONDict:
    getter = resolve_nvapi_function("NvAPI_GPU_GetThermalSettings", query_interface=query)
    output = NvApiThermalSettings()
    version = output.version
    if getter is None or not _succeeded(
        getter(device.handle, _ALL_THERMAL_TARGETS, ctypes.pointer(output)),
        "temperature",
        device,
        gate,
    ):
        return {}
    if output.version != version or output.count > len(output.sensors):
        return _reject_response("temperature", device, gate)
    for index in range(output.count):
        sensor = output.sensors[index]
        if sensor.target == _GPU_THERMAL_TARGET and 0 < sensor.current < 256:
            return {"temperature": sensor.current}
    return {}


def _read_clocks(
    device: NvApiBoundDevice, query: Callable[[int], int | None], gate: NvmlGateProtocol
) -> JSONDict:
    getter = resolve_nvapi_function("NvAPI_GPU_GetAllClockFrequencies", query_interface=query)
    output = NvApiClockFrequencies()
    version = output.version
    if getter is None or not _succeeded(
        getter(device.handle, ctypes.pointer(output)), "clock", device, gate
    ):
        return {}
    if output.version != version:
        return _reject_response("clock", device, gate)
    return {
        field: output.domains[domain].frequency_khz / 1000
        for field, domain in _CLOCK_DOMAINS
        if output.domains[domain].present & 1 and output.domains[domain].frequency_khz > 0
    }


def _succeeded(status: int, sensor: str, device: NvApiBoundDevice, gate: NvmlGateProtocol) -> bool:
    if status != 0:
        gate.logger.trace(
            "NvAPI GPU %s unavailable for %s: native_status=%s",
            sensor,
            device.device.device_id,
            status,
        )
    return status == 0


def _reject_response(sensor: str, device: NvApiBoundDevice, gate: NvmlGateProtocol) -> JSONDict:
    gate.logger.warning("NvAPI GPU %s response is invalid for %s", sensor, device.device.device_id)
    return {}
