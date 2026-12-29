"""SoAI - Physically verified legacy radeon GEM capacity [backend/hardware/vendors/amd/radeon_memory.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes

from core.errors.exceptions import ValidationError
from core.hardware.linux_drm_queries import query_linux_drm_device
from hardware.gpu_inventory.drm_physical_observations import (
    read_drm_driver_binding,
    read_drm_primary_node,
)

__all__ = ("read_radeon_memory_capacity",)


class RadeonGemInfo(ctypes.Structure):
    _fields_ = (
        ("gart_bytes", ctypes.c_uint64),
        ("vram_bytes", ctypes.c_uint64),
        ("visible_vram_bytes", ctypes.c_uint64),
    )


def read_radeon_memory_capacity(device_path: str, pci_bdf: str) -> int | None:
    read_drm_driver_binding(device_path, pci_bdf, "radeon", "1002")
    _, device_number = read_drm_primary_node(device_path)
    result = RadeonGemInfo()
    if ctypes.sizeof(result) != 24:
        raise ValidationError("Radeon GEM capacity ABI is invalid.")
    query_linux_drm_device("radeon", pci_bdf, device_number, 0x1C, result)
    if result.visible_vram_bytes > result.vram_bytes or result.vram_bytes >= 2**63:
        raise ValidationError("Radeon native memory capacities conflict.")
    return result.vram_bytes or None
