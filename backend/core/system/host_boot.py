"""SoAI - Native host boot identity [backend/core/system/host_boot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from uuid import UUID, uuid5

from core.errors.exceptions import StateError
from core.filesystem.open_files import open_text
from core.platform.os import is_linux, is_windows
from core.system.process_birth import read_process_birth
from core.system.windows_ctypes import load_windows_system_library

__all__ = ("read_host_boot",)

_SYSTEM_BOOT_ENVIRONMENT_INFORMATION = 90
_WINDOWS_SYSTEM_PID = 4


class _BootEnvironment(ctypes.Structure):
    _fields_ = (
        ("identifier", ctypes.c_ubyte * 16),
        ("firmware_type", ctypes.c_uint32),
        ("boot_flags", ctypes.c_uint64),
    )


def _windows_boot() -> UUID:
    query = load_windows_system_library("ntdll.dll").NtQuerySystemInformation
    query.argtypes = [
        ctypes.c_uint32,
        ctypes.POINTER(_BootEnvironment),
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    query.restype = ctypes.c_int32
    environment = _BootEnvironment()
    length = ctypes.c_uint32()
    size = ctypes.sizeof(environment)
    status = query(
        _SYSTEM_BOOT_ENVIRONMENT_INFORMATION,
        ctypes.byref(environment),
        size,
        ctypes.byref(length),
    )
    if status != 0 or length.value != size:
        raise StateError(f"Windows boot query failed (status={status}, length={length.value}).")
    environment_id = UUID(bytes_le=bytes(environment.identifier))
    system = read_process_birth(_WINDOWS_SYSTEM_PID)
    if not environment_id.int or system.parent_pid != 0 or system.created_at_ms <= 0:
        raise StateError("Windows kernel boot evidence is invalid.")
    return uuid5(environment_id, str(system.created_at_ms))


def _observe_boot() -> UUID:
    if is_windows():
        return _windows_boot()
    if is_linux():
        with open_text("/proc/sys/kernel/random/boot_id", encoding="ascii") as stream:
            value = stream.read(38).removesuffix("\n")
        identifier = UUID(value)
        if str(identifier) != value:
            raise StateError("Invalid kernel boot identifier.")
        return identifier
    raise StateError("Native boot identity is unavailable on this platform.")


def read_host_boot() -> UUID:
    try:
        identifier = _observe_boot()
        if not identifier.int or identifier != _observe_boot():
            raise StateError("Native boot identity is empty or inconsistent.")
        return identifier
    except (OSError, ValueError) as exception:
        raise StateError("Cannot establish native boot identity.") from exception
