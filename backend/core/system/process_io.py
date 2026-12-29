"""SoAI - Current-process disk byte counters across platforms [backend/core/system/process_io.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import errno
import os
import sys
from ctypes.util import find_library
from dataclasses import dataclass
from functools import lru_cache

import psutil

__all__ = ("ProcessIOCounters", "read_current_process_io")

RUSAGE_INFO_V2 = 2


@dataclass(frozen=True, slots=True)
class ProcessIOCounters:
    read_bytes: int
    write_bytes: int


class _DarwinResourceUsage(ctypes.Structure):
    _fields_ = [
        ("ri_uuid", ctypes.c_uint8 * 16),
        ("ri_user_time", ctypes.c_uint64),
        ("ri_system_time", ctypes.c_uint64),
        ("ri_pkg_idle_wkups", ctypes.c_uint64),
        ("ri_interrupt_wkups", ctypes.c_uint64),
        ("ri_pageins", ctypes.c_uint64),
        ("ri_wired_size", ctypes.c_uint64),
        ("ri_resident_size", ctypes.c_uint64),
        ("ri_phys_footprint", ctypes.c_uint64),
        ("ri_proc_start_abstime", ctypes.c_uint64),
        ("ri_proc_exit_abstime", ctypes.c_uint64),
        ("ri_child_user_time", ctypes.c_uint64),
        ("ri_child_system_time", ctypes.c_uint64),
        ("ri_child_pkg_idle_wkups", ctypes.c_uint64),
        ("ri_child_interrupt_wkups", ctypes.c_uint64),
        ("ri_child_pageins", ctypes.c_uint64),
        ("ri_child_elapsed_abstime", ctypes.c_uint64),
        ("ri_diskio_bytesread", ctypes.c_uint64),
        ("ri_diskio_byteswritten", ctypes.c_uint64),
    ]


@lru_cache(maxsize=1)
def _load_darwin_library() -> ctypes.CDLL:
    library_path = find_library("proc")
    if library_path is None:
        raise OSError(errno.ENOSYS, "Native process I/O library is unavailable.")
    library = ctypes.CDLL(library_path, use_errno=True)
    try:
        query = library.proc_pid_rusage
    except AttributeError as exception:
        raise OSError(errno.ENOSYS, "Native process I/O query is unavailable.") from exception
    query.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    query.restype = ctypes.c_int
    return library


def read_current_process_io() -> ProcessIOCounters:
    if sys.platform == "darwin":
        library = _load_darwin_library()
        usage = _DarwinResourceUsage()
        ctypes.set_errno(0)
        if library.proc_pid_rusage(os.getpid(), RUSAGE_INFO_V2, ctypes.byref(usage)) != 0:
            raise OSError(
                ctypes.get_errno() or errno.EIO,
                "Native process I/O counters could not be inspected.",
            )
        return ProcessIOCounters(usage.ri_diskio_bytesread, usage.ri_diskio_byteswritten)
    if sys.platform not in ("linux", "win32"):
        raise OSError(errno.ENOSYS, "Process I/O monitoring is unavailable on this platform.")
    counters = psutil.Process().io_counters()
    return ProcessIOCounters(counters.read_bytes, counters.write_bytes)
