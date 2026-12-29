"""SoAI - Kinds of change the Windows volume journal holds for a file [backend/core/files/windows_change_journal.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import struct
from collections.abc import Generator
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass, field

from core.files.windows_handle_operations import close_windows_handle
from core.system.windows_ctypes import last_windows_error, load_kernel32

__all__ = ("WindowsChangeJournal",)

_FILE_TRAVERSE = 0x20
_FILE_SHARE_ALL = 0x7
_OPEN_EXISTING = 3
_QUERY_JOURNAL = 0x000900F4
_READ_UNPRIVILEGED_JOURNAL = 0x000903AB
_SECURITY_CHANGE_AND_CLOSE = 0x80000800
_BUFFER_BYTES = 1048576
_PATH_CHARACTERS = 32768


@dataclass(slots=True)
class _JournalExtract:
    start: int
    end: int
    reasons: dict[int, dict[int, int]] = field(default_factory=dict[int, dict[int, int]])


class WindowsChangeJournal:
    def __init__(self) -> None:
        self._extracts: dict[str, _JournalExtract] = {}

    def only_permissions_changed(self, path: str, inode: int, since: int, until: int) -> bool:
        volume = _volume_name(path)
        extract = self._extracts.get(volume)
        if extract is None:
            extract = self._extracts[volume] = _JournalExtract(since, since)
        with _open_volume(volume) as handle:
            if since < extract.start:
                _read_changes(handle, extract, since, extract.start)
                extract.start = since
            if until >= extract.end:
                extract.end = _read_changes(handle, extract, extract.end, None)
        changes = extract.reasons.get(inode, {})
        if since not in changes or until not in changes:
            return False
        return all(
            reason & ~_SECURITY_CHANGE_AND_CLOSE == 0
            for sequence, reason in changes.items()
            if since < sequence <= until
        )


def _volume_name(path: str) -> str:
    kernel = load_kernel32()
    mount_point = ctypes.create_unicode_buffer(_PATH_CHARACTERS)
    volume = ctypes.create_unicode_buffer(_PATH_CHARACTERS)
    if not kernel.GetVolumePathNameW(
        ctypes.c_wchar_p(path), mount_point, _PATH_CHARACTERS
    ) or not kernel.GetVolumeNameForVolumeMountPointW(mount_point, volume, _PATH_CHARACTERS):
        raise OSError(last_windows_error(), "Windows could not name the volume of a model file.")
    return volume.value.rstrip("\\")


@contextmanager
def _open_volume(volume: str) -> Generator[int]:
    kernel = load_kernel32()
    create = kernel.CreateFileW
    create.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    create.restype = wintypes.HANDLE
    handle = create(volume, _FILE_TRAVERSE, _FILE_SHARE_ALL, None, _OPEN_EXISTING, 0, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        raise OSError(last_windows_error(), "Windows could not open the volume of a model file.")
    try:
        yield handle
    finally:
        close_windows_handle(handle)


def _control(handle: int, code: int, request: bytes, capacity: int) -> bytes:
    control = load_kernel32().DeviceIoControl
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
    content = ctypes.create_string_buffer(capacity)
    returned = wintypes.DWORD()
    source = ctypes.create_string_buffer(request, len(request)) if request else None
    if not control(
        handle, code, source, len(request), content, capacity, ctypes.byref(returned), None
    ):
        raise OSError(last_windows_error(), "Windows could not read its volume change journal.")
    return ctypes.string_at(content, returned.value)


def _read_changes(handle: int, extract: _JournalExtract, start: int, stop: int | None) -> int:
    journal, _first, following = struct.unpack_from(
        "<Qqq", _control(handle, _QUERY_JOURNAL, b"", 80)
    )
    limit = following if stop is None else stop
    while start < limit:
        request = struct.pack("<qIIQQQ", start, 0xFFFFFFFF, 0, 0, 0, journal)
        content = _control(handle, _READ_UNPRIVILEGED_JOURNAL, request, _BUFFER_BYTES)
        (next_start,) = struct.unpack_from("<q", content)
        offset = 8
        while offset + 60 <= len(content):
            size, major, _minor, reference, _parent, sequence, _time, reason = struct.unpack_from(
                "<IHHQQqqI", content, offset
            )
            if major != 2 or size < 60:
                raise OSError("Windows returned an unsupported change journal record.")
            if reference not in extract.reasons:
                extract.reasons[reference] = {}
            extract.reasons[reference][sequence] = reason
            offset += size
        if next_start <= start:
            raise OSError("The Windows change journal did not advance.")
        start = next_start
    return start
