"""SoAI - Physically verified Linux DRM query lifetime [backend/core/hardware/linux_drm_queries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import errno
import os

from core.errors.exceptions import StateError, ValidationError
from core.hardware.gpu_identity_normalization import observed_pci_bdf_components
from core.validation.strict_integer import is_strict_int

__all__ = ("query_linux_drm_device",)


def query_linux_drm_device(
    driver: str,
    pci_bdf: str,
    device_number: tuple[int, int],
    command: int,
    argument: ctypes.Structure,
) -> None:
    address = observed_pci_bdf_components(pci_bdf)
    if address is None or address[0] is None or address[3] is None:
        raise ValidationError("DRM query requires a complete physical PCI locator.")
    if not driver or not driver.isascii() or not driver.replace("_", "").replace("-", "").isalnum():
        raise ValidationError("DRM query requires its explicit native driver.")
    if len(device_number) != 2 or any(
        not is_strict_int(value) or value < 0 for value in device_number
    ):
        raise ValidationError("DRM query requires its native physical node.")
    if (
        not is_strict_int(command)
        or not 0 <= command < 0x60
        or not isinstance(argument, ctypes.Structure)
    ):
        raise ValidationError("DRM query requires its explicit native driver, node and ABI.")
    library = ctypes.CDLL("libdrm.so.2", use_errno=True)
    library.drmOpen.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    library.drmOpen.restype = ctypes.c_int32
    library.drmCommandWriteRead.argtypes = [
        ctypes.c_int32,
        ctypes.c_ulong,
        ctypes.c_void_p,
        ctypes.c_ulong,
    ]
    library.drmCommandWriteRead.restype = ctypes.c_int32
    bus_id = f"pci:{address[0]:04x}:{address[1]:02x}:{address[2]:02x}.{address[3]}".encode("ascii")
    descriptor = library.drmOpen(driver.encode("ascii"), bus_id)
    if descriptor < 0:
        native_errno = ctypes.get_errno()
        if native_errno in (errno.EACCES, errno.EPERM):
            raise PermissionError("DRM query requires native device permission.")
        raise StateError("DRM device could not be opened.", details={"native_errno": native_errno})
    try:
        actual_device = os.fstat(descriptor).st_rdev
        if (os.major(actual_device), os.minor(actual_device)) != device_number:
            raise ValidationError("DRM descriptor contradicts the selected physical node.")
        status = library.drmCommandWriteRead(
            descriptor, command, ctypes.byref(argument), ctypes.sizeof(argument)
        )
        if status in (-errno.EACCES, -errno.EPERM):
            raise PermissionError("DRM query requires native device permission.")
        if status != 0:
            raise StateError("DRM native query failed.", details={"native_status": status})
    finally:
        os.close(descriptor)
