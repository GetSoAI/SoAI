"""SoAI - Descriptor-bound Windows file change evidence [backend/core/files/windows_file_change.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import os
import struct
from ctypes import wintypes

from core.errors.exceptions import ValidationError
from core.files.file_identity import FileIdentity
from core.files.windows_handle_operations import windows_handle_from_descriptor
from core.files.windows_managed_path_handles import open_windows_managed_path_handles
from core.system.windows_ctypes import load_kernel32
from core.types.json import JSONDict

__all__ = ("windows_file_change",)

_FSCTL_READ_FILE_USN_DATA = 0x000900EB
_FILE_BASIC_INFO = 0


def _read_usn(record: bytes, inode: int) -> int | None:
    if len(record) < 60:
        return None
    size, major, minor, reference, _parent, sequence = struct.unpack_from("<IHHQQq", record)
    if size != len(record) or (major, minor) != (2, 0) or reference != inode or sequence <= 0:
        return None
    return int(sequence)


def _change_evidence(handle: int, inode: int) -> JSONDict | None:
    kernel = load_kernel32()
    control = kernel.DeviceIoControl
    control.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    )
    control.restype = wintypes.BOOL
    record = ctypes.create_string_buffer(1024)
    returned = wintypes.DWORD()
    if not control(
        handle,
        _FSCTL_READ_FILE_USN_DATA,
        None,
        0,
        record,
        len(record),
        ctypes.byref(returned),
        None,
    ):
        return None
    sequence = _read_usn(record.raw[: returned.value], inode)
    if sequence is None:
        return None
    information = kernel.GetFileInformationByHandleEx
    information.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    information.restype = wintypes.BOOL
    basic = (ctypes.c_int64 * 5)()
    if not information(handle, _FILE_BASIC_INFO, basic, ctypes.sizeof(basic)) or basic[3] <= 0:
        return None
    return {"usn": sequence, "change_time": basic[3]}


def windows_file_change(path: str, identity: FileIdentity) -> JSONDict | None:
    with open_windows_managed_path_handles(
        os.path.dirname(path), path, read_leaf=True, require_directory=False
    ) as opened:
        if not identity.matches_path_snapshot(FileIdentity.from_stat(opened.stat_result)):
            raise ValidationError("Model file changed before checksum verification.")
        descriptor = opened.detach_leaf_file_descriptor()
        try:
            return _change_evidence(windows_handle_from_descriptor(descriptor), identity.inode)
        finally:
            os.close(descriptor)
