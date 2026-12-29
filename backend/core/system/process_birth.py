"""SoAI - Bootstrap-safe native process birth observations [backend/core/system/process_birth.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import errno
import os
import sys
from ctypes import wintypes
from ctypes.util import find_library
from dataclasses import dataclass

from core.errors.exceptions import StateError
from core.files.windows_handle_operations import close_windows_handle
from core.filesystem.open_files import open_binary
from core.system.windows_ctypes import last_windows_error, load_kernel32
from core.validation.integers import is_positive_strict_int

__all__ = (
    "LINUX_PROCESS_STAT_MAX_BYTES",
    "LinuxProcessStat",
    "ProcessBirth",
    "read_darwin_process_birth",
    "read_linux_process_stat",
    "read_linux_zombie_parent_pid",
    "read_process_birth",
    "read_process_ancestor_birth",
)

LINUX_PROCESS_STAT_MAX_BYTES = 8192


@dataclass(frozen=True, slots=True)
class LinuxProcessStat:
    parent_pid: int
    start_token: int


@dataclass(frozen=True, slots=True)
class ProcessBirth:
    parent_pid: int
    created_at_ms: int


class _WindowsProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("usage", wintypes.DWORD),
        ("pid", wintypes.DWORD),
        ("heap", ctypes.c_size_t),
        ("module", wintypes.DWORD),
        ("threads", wintypes.DWORD),
        ("parent_pid", wintypes.DWORD),
        ("priority", wintypes.LONG),
        ("flags", wintypes.DWORD),
        ("executable", wintypes.WCHAR * 260),
    ]


class _DarwinProcessInformation(ctypes.Structure):
    _fields_ = [
        ("flags", ctypes.c_uint32),
        ("status", ctypes.c_uint32),
        ("exit_status", ctypes.c_uint32),
        ("pid", ctypes.c_uint32),
        ("parent_pid", ctypes.c_uint32),
        ("uid", ctypes.c_uint32),
        ("gid", ctypes.c_uint32),
        ("real_uid", ctypes.c_uint32),
        ("real_gid", ctypes.c_uint32),
        ("saved_uid", ctypes.c_uint32),
        ("saved_gid", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32),
        ("command", ctypes.c_char * 16),
        ("name", ctypes.c_char * 32),
        ("files", ctypes.c_uint32),
        ("group", ctypes.c_uint32),
        ("job_count", ctypes.c_uint32),
        ("device", ctypes.c_uint32),
        ("terminal_group", ctypes.c_uint32),
        ("priority", ctypes.c_int32),
        ("started_seconds", ctypes.c_uint64),
        ("started_microseconds", ctypes.c_uint64),
    ]


def _read_linux_birth(pid: int) -> ProcessBirth:
    process_stat = read_linux_process_stat(pid)
    if process_stat is None:
        raise ProcessLookupError(errno.ESRCH, "Process is unavailable.")
    with open_binary("/proc/stat", mode="rb") as handle:
        for line in handle:
            if line.startswith(b"btime "):
                boot_seconds = int(line.split()[1])
                break
        else:
            raise StateError("Native boot identity is unavailable.")
    created_seconds = boot_seconds + process_stat.start_token / os.sysconf("SC_CLK_TCK")
    return ProcessBirth(process_stat.parent_pid, int(created_seconds * 1000.0))


def read_linux_process_stat(pid: int) -> LinuxProcessStat | None:
    fields = _read_linux_stat_fields(pid)
    if fields is None:
        return None
    return LinuxProcessStat(int(fields[1]), int(fields[19]))


def read_linux_zombie_parent_pid(pid: int) -> int | None:
    fields = _read_linux_stat_fields(pid)
    if fields is None:
        return None
    state, thread_count = fields[0], fields[17]
    if state != "Z" or thread_count != "1":
        return None
    return int(fields[1])


def _read_linux_stat_fields(pid: int) -> list[str] | None:
    try:
        with open_binary(f"/proc/{pid}/stat", mode="rb", buffering=0) as stat_file:
            raw_stat = stat_file.read(LINUX_PROCESS_STAT_MAX_BYTES + 1).decode(
                "ascii", errors="surrogateescape"
            )
    except (FileNotFoundError, ProcessLookupError):
        return None
    command_end = raw_stat.rfind(")")
    raw_pid, separator, _command = raw_stat[:command_end].partition(" (")
    fields = raw_stat[command_end + 1 :].split()
    structure_valid = bool(separator) and raw_pid == str(pid) and len(fields) >= 20
    if len(raw_stat) > LINUX_PROCESS_STAT_MAX_BYTES or command_end < 0 or not structure_valid:
        raise OSError(f"Process {pid} returned an invalid bounded stat observation.")
    if (
        len(fields[0]) != 1
        or not fields[1].isdecimal()
        or not fields[19].isdecimal()
        or len(fields[1]) > 20
        or len(fields[19]) > 20
    ):
        raise OSError(f"Process {pid} returned an invalid bounded stat observation.")
    return fields


def _read_windows_birth(pid: int) -> ProcessBirth:
    kernel = load_kernel32()
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        error = last_windows_error()
        if error == 87:
            raise ProcessLookupError(errno.ESRCH, "Process is unavailable.")
        if error == 5:
            raise PermissionError(errno.EACCES, "Native process identity access was denied.")
        raise OSError(error, "Native process identity could not be inspected.")
    try:
        timestamps = (
            wintypes.FILETIME(),
            wintypes.FILETIME(),
            wintypes.FILETIME(),
            wintypes.FILETIME(),
        )
        kernel.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            *([ctypes.POINTER(wintypes.FILETIME)] * 4),
        ]
        kernel.GetProcessTimes.restype = wintypes.BOOL
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in timestamps)):
            raise OSError(last_windows_error(), "Native process birth could not be inspected.")
        kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
        if not snapshot or snapshot == ctypes.c_void_p(-1).value:
            raise OSError(last_windows_error(), "Native process ancestry could not be inspected.")
        try:
            entry = _WindowsProcessEntry(size=ctypes.sizeof(_WindowsProcessEntry))
            kernel.Process32FirstW.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(_WindowsProcessEntry),
            ]
            kernel.Process32FirstW.restype = wintypes.BOOL
            kernel.Process32NextW.argtypes = kernel.Process32FirstW.argtypes
            kernel.Process32NextW.restype = wintypes.BOOL
            found = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
            while found and entry.pid != pid:
                found = kernel.Process32NextW(snapshot, ctypes.byref(entry))
            if not found:
                error = last_windows_error()
                if error != 18:
                    raise OSError(error or errno.EIO, "Native process enumeration failed.")
                exit_code = wintypes.DWORD()
                kernel.GetExitCodeProcess.argtypes = [
                    wintypes.HANDLE,
                    ctypes.POINTER(wintypes.DWORD),
                ]
                kernel.GetExitCodeProcess.restype = wintypes.BOOL
                if not kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    raise OSError(
                        last_windows_error(), "Native process exit status is unavailable."
                    )
                if exit_code.value == 259:
                    raise StateError(
                        "A live process was missing from the native identity snapshot."
                    )
                raise ProcessLookupError(errno.ESRCH, "Process is unavailable.")
            ticks = (timestamps[0].dwHighDateTime << 32) | timestamps[0].dwLowDateTime
            created_seconds = ticks / 10000000.0 - 11644473600.0
            return ProcessBirth(int(entry.parent_pid), int(created_seconds * 1000.0))
        finally:
            close_windows_handle(snapshot)
    finally:
        close_windows_handle(handle)


def _require_native_pid(pid: int) -> None:
    if not is_positive_strict_int(pid) or pid > 2**31 - 1:
        raise ValueError("Process identity requires a positive PID.")


def read_darwin_process_birth(pid: int) -> tuple[int, float]:
    _require_native_pid(pid)
    library_path = find_library("proc")
    if library_path is None:
        raise StateError("Native process identity library is unavailable.")
    library = ctypes.CDLL(library_path, use_errno=True)
    library.proc_pidinfo.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    library.proc_pidinfo.restype = ctypes.c_int
    information = _DarwinProcessInformation()
    size = ctypes.sizeof(information)
    actual = library.proc_pidinfo(pid, 3, 0, ctypes.byref(information), size)
    if actual != size:
        error = ctypes.get_errno()
        raise OSError(error or errno.EIO, "Native process identity could not be inspected.")
    if information.pid != pid:
        raise StateError("Native process identity changed during inspection.")
    if information.started_seconds == 0 or information.started_microseconds >= 1_000_000:
        raise StateError("Native process creation time is invalid.")
    seconds = information.started_seconds + information.started_microseconds / 1_000_000.0
    return int(information.parent_pid), seconds


def read_process_birth(pid: int) -> ProcessBirth:
    if sys.platform == "darwin":
        parent_pid, seconds = read_darwin_process_birth(pid)
        return ProcessBirth(parent_pid, int(seconds * 1000.0))
    _require_native_pid(pid)
    if sys.platform == "linux":
        return _read_linux_birth(pid)
    if sys.platform == "win32":
        return _read_windows_birth(pid)
    raise StateError("Native process identity is unavailable on this platform.")


def read_process_ancestor_birth(pid: int, ancestor_pid: int) -> ProcessBirth | None:
    descendant = read_process_birth(pid)
    parent_pid = descendant.parent_pid
    inspected: set[int] = set()
    while parent_pid > 0 and parent_pid not in inspected:
        inspected.add(parent_pid)
        parent = read_process_birth(parent_pid)
        if parent.created_at_ms > descendant.created_at_ms:
            break
        if parent_pid == ancestor_pid:
            return parent
        descendant = parent
        parent_pid = parent.parent_pid
    return None
