"""SoAI - Handle-bound Windows copy timestamps and permissions [backend/core/files/windows_file_metadata.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from struct import pack

from core.system.windows_ctypes import last_windows_error, load_kernel32

__all__ = ("copy_windows_handle_metadata",)


def _read_basic_information(handle: int) -> bytes:
    query = load_kernel32().GetFileInformationByHandleEx
    query.argtypes = (ctypes.c_void_p, ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32)
    query.restype = ctypes.c_int32
    information = ctypes.create_string_buffer(40)
    if not query(handle, 0, ctypes.byref(information), 40):
        error_number = last_windows_error()
        raise OSError(error_number, "Windows copy metadata could not be read.", None, error_number)
    return information.raw


def copy_windows_handle_metadata(source: int, destination: int) -> None:
    source_information = _read_basic_information(source)
    destination_information = _read_basic_information(destination)
    attributes = int.from_bytes(destination_information[32:36], "little") & ~0x81
    attributes |= int.from_bytes(source_information[32:36], "little") & 1
    information = ctypes.create_string_buffer(
        pack(
            "<qqqqI4x",
            0,
            int.from_bytes(source_information[8:16], "little", signed=True),
            int.from_bytes(source_information[16:24], "little", signed=True),
            0,
            attributes or 0x80,
        ),
        40,
    )
    update = load_kernel32().SetFileInformationByHandle
    update.argtypes = (ctypes.c_void_p, ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32)
    update.restype = ctypes.c_int32
    if not update(destination, 0, ctypes.byref(information), 40):
        error_number = last_windows_error()
        raise OSError(
            error_number, "Windows copy metadata could not be preserved.", None, error_number
        )
