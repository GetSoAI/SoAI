"""SoAI - Vulkan GPU capability observation through physical binding [backend/hardware/gpu_inventory/vulkan_physical_acquisition.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import copy
import ctypes
import threading

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.hardware.gpu_physical_identity import GPUPhysicalBindingState
from core.hardware.gpu_physical_observations import read_gpu_physical_identity
from core.hardware.vulkan_physical_acquisition import (
    acquire_vulkan_physical_devices,
    load_vulkan_library,
)
from core.hardware.windows_adapter_address import load_windows_adapter_library
from core.logging.trace import get_logger
from core.timing.monotonic import monotonic_ms
from core.types.json import JSONDict
from hardware.gpu_inventory.physical_binding import resolve_gpu_physical_binding

__all__ = ("VulkanDeviceRoster", "observe_vulkan_gpu_capabilities")

LOGGER_NAME = "SoAI.hardware.gpu_inventory.vulkan_physical_acquisition"
OPERATION = "hardware.vulkan.physical_acquisition"
VULKAN_GPU_DEVICE_TYPES = (1, 2)
VULKAN_DEVICE_REVALIDATION_MS = 60_000
GPU_ROSTER_FINGERPRINT_FIELDS = (
    "type",
    "pci_vendor_id",
    "pci_device_id",
    "pci_bdf_full",
    "gpu_uuid",
    "native_device_path",
    "windows_pnp_instance_id",
    "driver_version",
    "native_driver_version",
    "kernel_driver",
    "platform_driver",
)


def _vulkan_roster_fingerprint(gpus: list[JSONDict]) -> tuple[tuple[str, ...], ...]:
    return tuple(
        sorted(
            tuple(repr(gpu.get(field)) for field in GPU_ROSTER_FINGERPRINT_FIELDS) for gpu in gpus
        )
    )


class VulkanDeviceRoster:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fingerprint: tuple[tuple[str, ...], ...] | None = None
        self._devices: tuple[JSONDict, ...] = ()
        self._observed_at_ms = 0

    def acquire(self, gpus: list[JSONDict]) -> tuple[JSONDict, ...]:
        fingerprint = _vulkan_roster_fingerprint(gpus)
        with self._lock:
            if (
                self._fingerprint == fingerprint
                and monotonic_ms() - self._observed_at_ms < VULKAN_DEVICE_REVALIDATION_MS
            ):
                return copy.deepcopy(self._devices)
            self._fingerprint = None
            devices = tuple(
                acquire_vulkan_physical_devices(
                    load_vulkan_library(), load_windows_adapter_library()
                )
            )
            self._fingerprint = fingerprint
            self._devices = devices
            self._observed_at_ms = monotonic_ms()
            return copy.deepcopy(devices)


def observe_vulkan_gpu_capabilities(
    gpus: list[JSONDict],
    library: ctypes.CDLL | None = None,
    *,
    roster: VulkanDeviceRoster | None = None,
) -> None:
    if not gpus:
        return
    try:
        acquired = (
            roster.acquire(gpus)
            if library is None and roster is not None
            else acquire_vulkan_physical_devices(
                library if library is not None else load_vulkan_library(),
                load_windows_adapter_library(),
            )
        )
        devices = tuple(
            device
            for device in acquired
            if device.get("vulkan_device_type") in VULKAN_GPU_DEVICE_TYPES
        )
    except (OSError, TypeError, AttributeError, StateError, ValidationError) as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Vulkan physical GPU capability observation is unavailable.",
            operation=OPERATION,
            level="trace",
        )
        for gpu in gpus:
            gpu["vulkan_supported"] = None
            gpu["vulkan_enumeration_state"] = "degraded"
        return
    for gpu in gpus:
        binding = resolve_gpu_physical_binding(gpu, list(devices))
        unbound_vendor_devices = any(
            device.get("type") == gpu.get("type") and read_gpu_physical_identity(device) is None
            for device in devices
        )
        contradictory_ids = any(
            any(
                isinstance(device.get(field), str)
                and isinstance(gpu.get(field), str)
                and str(device[field]).casefold() != str(gpu[field]).casefold()
                for field in ("pci_vendor_id", "pci_device_id")
            )
            and resolve_gpu_physical_binding(gpu, [device]).state == GPUPhysicalBindingState.BOUND
            for device in devices
        )
        if binding.state == GPUPhysicalBindingState.BOUND and not contradictory_ids:
            gpu["vulkan_supported"] = True
        elif (
            unbound_vendor_devices
            or contradictory_ids
            or binding.state
            in (
                GPUPhysicalBindingState.IDENTITY_CONFLICT,
                GPUPhysicalBindingState.INVALID_RESPONSE,
                GPUPhysicalBindingState.IDENTITY_UNAVAILABLE,
            )
        ):
            gpu["vulkan_supported"] = None
        else:
            gpu["vulkan_supported"] = False
        gpu["vulkan_enumeration_state"] = "observed"
