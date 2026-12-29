"""SoAI - Physically verified AMDGPU kernel device information [backend/hardware/vendors/amd/amdgpu_device_information.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.hardware.linux_drm_queries import query_linux_drm_device
from hardware.gpu_inventory.drm_physical_observations import (
    read_drm_driver_binding,
    read_drm_primary_node,
)

__all__ = ("AmdgpuDeviceInformation", "read_amdgpu_device_information")


class AmdgpuInformationRequest(ctypes.Structure):
    _fields_ = (
        ("return_pointer", ctypes.c_uint64),
        ("return_size", ctypes.c_uint32),
        ("query", ctypes.c_uint32),
        ("parameters", ctypes.c_uint32 * 4),
    )


class AmdgpuDeviceInformationPrefix(ctypes.Structure):
    _fields_ = (
        ("device_id", ctypes.c_uint32),
        ("chip_revision", ctypes.c_uint32),
        ("external_revision", ctypes.c_uint32),
        ("pci_revision", ctypes.c_uint32),
        ("family", ctypes.c_uint32),
        ("shader_engines", ctypes.c_uint32),
        ("shader_arrays", ctypes.c_uint32),
        ("counter_frequency_khz", ctypes.c_uint32),
    )


@dataclass(frozen=True, slots=True)
class AmdgpuDeviceInformation:
    family: int
    counter_frequency_khz: int
    primary_minor: int


def read_amdgpu_device_information(device_path: str, pci_bdf: str) -> AmdgpuDeviceInformation:
    identity = read_drm_driver_binding(device_path, pci_bdf, "amdgpu", "1002")
    _, device_number = read_drm_primary_node(device_path)
    result = AmdgpuDeviceInformationPrefix()
    request = AmdgpuInformationRequest(ctypes.addressof(result), ctypes.sizeof(result), 0x16)
    if ctypes.sizeof(result) != 32 or ctypes.sizeof(request) != 32:
        raise ValidationError("AMDGPU device information ABI is invalid.")
    query_linux_drm_device("amdgpu", pci_bdf, device_number, 0x05, request)
    if (
        not 0 < result.device_id <= 0xFFFF
        or identity.get("PCI_ID", "").lower() != f"1002:{result.device_id:04x}"
        or result.family == 0
        or result.counter_frequency_khz == 0
    ):
        raise ValidationError("AMDGPU information contradicts the selected physical device.")
    read_drm_driver_binding(device_path, pci_bdf, "amdgpu", "1002")
    return AmdgpuDeviceInformation(result.family, result.counter_frequency_khz, device_number[1])
