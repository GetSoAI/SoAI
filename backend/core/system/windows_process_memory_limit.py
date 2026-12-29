"""SoAI - Windows job memory limit for the current process [backend/core/system/windows_process_memory_limit.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from ctypes import wintypes

from core.errors.exceptions import ProcessError
from core.system.windows_ctypes import last_windows_error, load_kernel32
from core.system.windows_job_types import (
    WindowsJobBasicLimitInformation,
    WindowsJobExtendedLimitInformation,
)

__all__ = ("limit_windows_process_memory",)

_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
_JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100


def limit_windows_process_memory(max_bytes: int) -> None:
    kernel32 = load_kernel32()
    create_job = kernel32.CreateJobObjectW
    create_job.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    create_job.restype = wintypes.HANDLE
    set_information = kernel32.SetInformationJobObject
    set_information.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    set_information.restype = wintypes.BOOL
    assign_process = kernel32.AssignProcessToJobObject
    assign_process.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    assign_process.restype = wintypes.BOOL
    get_current_process = kernel32.GetCurrentProcess
    get_current_process.argtypes = ()
    get_current_process.restype = wintypes.HANDLE
    information = WindowsJobExtendedLimitInformation(
        BasicLimitInformation=WindowsJobBasicLimitInformation(
            LimitFlags=_JOB_OBJECT_LIMIT_PROCESS_MEMORY
        ),
        ProcessMemoryLimit=max_bytes,
    )
    job = create_job(None, None)
    if not (
        job
        and set_information(
            job,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
            ctypes.byref(information),
            ctypes.sizeof(information),
        )
        and assign_process(job, get_current_process())
    ):
        raise ProcessError(
            "Process memory limit could not be applied.",
            details={"windows_error": last_windows_error()},
        )
