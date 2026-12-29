"""SoAI - Native i915 device memory regions [backend/hardware/vendors/intel/i915_memory.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import errno
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.hardware.linux_drm_queries import query_linux_drm_device
from hardware.gpu_inventory.drm_physical_observations import (
    read_drm_driver_binding,
    read_drm_primary_node,
)
from hardware.gpu_inventory.memory_metrics import bytes_to_mebibytes, memory_percent_used

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("read_i915_device_memory",)

QUERY_COMMAND = 0x39
MEMORY_REGIONS_QUERY = 4
DEVICE_MEMORY_CLASS = 1
MAX_MEMORY_REGIONS = 16


class I915QueryItem(ctypes.Structure):
    _fields_ = (
        ("query_id", ctypes.c_uint64),
        ("length", ctypes.c_int32),
        ("flags", ctypes.c_uint32),
        ("data_address", ctypes.c_uint64),
    )


class I915Query(ctypes.Structure):
    _fields_ = (
        ("item_count", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("items_address", ctypes.c_uint64),
    )


class I915MemoryRegion(ctypes.Structure):
    _fields_ = (
        ("memory_class", ctypes.c_uint16),
        ("memory_instance", ctypes.c_uint16),
        ("reserved_header", ctypes.c_uint32),
        ("probed_bytes", ctypes.c_uint64),
        ("unallocated_bytes", ctypes.c_uint64),
        ("reserved", ctypes.c_uint64 * 8),
    )


class I915MemoryRegions(ctypes.Structure):
    _fields_ = (
        ("region_count", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32 * 3),
        ("regions", I915MemoryRegion * MAX_MEMORY_REGIONS),
    )


def read_i915_device_memory(device_path: str, pci_bdf: str) -> JSONDict:
    read_drm_driver_binding(device_path, pci_bdf, "i915", "8086")
    _, device_number = read_drm_primary_node(device_path)
    size_request = I915QueryItem(query_id=MEMORY_REGIONS_QUERY)
    _query_item(pci_bdf, device_number, size_request)
    if size_request.length == -errno.EINVAL:
        return {"memory_type": "shared"}
    memory = I915MemoryRegions()
    if not 0 < size_request.length <= ctypes.sizeof(memory):
        raise ValidationError(
            "i915 memory region response has an unsupported size.",
            details={"length": size_request.length},
        )
    region_request = I915QueryItem(
        query_id=MEMORY_REGIONS_QUERY,
        length=size_request.length,
        data_address=ctypes.addressof(memory),
    )
    _query_item(pci_bdf, device_number, region_request)
    if region_request.length <= 0 or memory.region_count > MAX_MEMORY_REGIONS:
        raise ValidationError("i915 memory region response is invalid.")
    regions = [
        region
        for region in memory.regions[: memory.region_count]
        if region.memory_class == DEVICE_MEMORY_CLASS
    ]
    capacity = sum(region.probed_bytes for region in regions)
    if capacity == 0:
        return {"memory_type": "shared"}
    metrics: JSONDict = {
        "memory_type": "dedicated",
        "memory_total_bytes": capacity,
        "memory_total_source": "i915.DRM_I915_QUERY_MEMORY_REGIONS",
    }
    used = capacity - sum(region.unallocated_bytes for region in regions)
    if 0 < used <= capacity:
        metrics["memory_used_mb"] = bytes_to_mebibytes(used)
        metrics["percent_used"] = memory_percent_used(used, capacity)
    return metrics


def _query_item(pci_bdf: str, device_number: tuple[int, int], item: I915QueryItem) -> None:
    query = I915Query(item_count=1, items_address=ctypes.addressof(item))
    query_linux_drm_device("i915", pci_bdf, device_number, QUERY_COMMAND, query)
