"""SoAI - Suspended Windows child containment and verified job exit [backend/core/system/windows_process_jobs.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import subprocess
from collections.abc import Callable
from ctypes import wintypes
from types import TracebackType
from typing import TYPE_CHECKING

from core.concurrency.deadlines import MonotonicDeadline
from core.errors.exceptions import ProcessError
from core.files.windows_handle_operations import close_windows_handle
from core.system.windows_ctypes import last_windows_error, load_kernel32
from core.system.windows_job_types import (
    WindowsJobAccountingInformation,
    WindowsJobBasicLimitInformation,
    WindowsJobExtendedLimitInformation,
    WindowsThreadEntry,
)
from core.timing.constants import MODERATE_DELAY_SEC
from core.timing.sleep import sleep_seconds
from core.validation.strict_numbers import require_positive_int_strict

if TYPE_CHECKING:
    from core.concurrency.protocols import CancellationTokenProtocol

__all__ = ("WindowsProcessJob",)

_JOB_EXTENDED_LIMIT_INFORMATION = 9
_JOB_ACCOUNTING_INFORMATION = 1
_JOB_KILL_ON_CLOSE = 0x00002000
_PROCESS_TERMINATE = 0x00000001
_PROCESS_SET_QUOTA = 0x00000100
_SYNCHRONIZE = 0x00100000
_THREAD_SUSPEND_RESUME = 0x00000002
_THREAD_QUERY_LIMITED_INFORMATION = 0x00000800
_SNAPSHOT_THREADS = 0x00000004
_WAIT_TIMED_OUT_RESULT = 258
_NO_MORE_FILES = 18
_INVALID_RESUME_COUNT = 0xFFFFFFFF


class WindowsProcessJob:
    def __init__(self) -> None:
        kernel = load_kernel32()
        create = kernel.CreateJobObjectW
        create.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        create.restype = wintypes.HANDLE
        handle = create(None, None)
        if not handle:
            raise OSError(last_windows_error(), "Windows child containment could not be created.")
        self._handle = int(handle)
        try:
            information = WindowsJobExtendedLimitInformation(
                BasicLimitInformation=WindowsJobBasicLimitInformation(LimitFlags=_JOB_KILL_ON_CLOSE)
            )
            configure = kernel.SetInformationJobObject
            configure.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
            configure.restype = wintypes.BOOL
            if not configure(
                self._handle,
                _JOB_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(information),
                ctypes.sizeof(information),
            ):
                raise OSError(
                    last_windows_error(), "Windows child containment could not be configured."
                )
        except (OSError, ValueError):
            self.close()
            raise

    def __enter__(self) -> WindowsProcessJob:
        return self

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        if self._handle:
            close_windows_handle(self._handle)
            self._handle = 0

    def assign_suspended_process(self, process_id: int) -> None:
        require_positive_int_strict(
            process_id, error_message="Contained process identity must be positive."
        )
        kernel = load_kernel32()
        open_process = kernel.OpenProcess
        open_process.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        open_process.restype = wintypes.HANDLE
        process_handle = open_process(
            _PROCESS_TERMINATE | _PROCESS_SET_QUOTA | _SYNCHRONIZE, False, process_id
        )
        if not process_handle:
            raise OSError(last_windows_error(), "The suspended child could not be retained.")
        try:
            assign = kernel.AssignProcessToJobObject
            assign.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
            assign.restype = wintypes.BOOL
            if not assign(self._handle, process_handle):
                raise OSError(last_windows_error(), "The suspended child could not be contained.")
            self._resume_initial_thread(process_id, int(process_handle))
        finally:
            close_windows_handle(int(process_handle))

    def admit_suspended_process(
        self,
        child: subprocess.Popen[str] | subprocess.Popen[bytes],
        deadline: MonotonicDeadline,
    ) -> None:
        admitted = False
        try:
            if deadline.expired():
                raise subprocess.TimeoutExpired(child.args, 0)
            self.assign_suspended_process(child.pid)
            admitted = True
        finally:
            if not admitted:
                child.kill()
                child.wait(timeout=deadline.remaining_seconds())

    def _resume_initial_thread(self, process_id: int, process_handle: int) -> None:
        kernel = load_kernel32()
        snapshot_threads = kernel.CreateToolhelp32Snapshot
        snapshot_threads.argtypes = (wintypes.DWORD, wintypes.DWORD)
        snapshot_threads.restype = wintypes.HANDLE
        snapshot = snapshot_threads(_SNAPSHOT_THREADS, 0)
        if snapshot is None or snapshot == wintypes.HANDLE(-1).value:
            raise OSError(
                last_windows_error(), "The suspended child thread could not be inspected."
            )
        thread_id: int | None = None
        try:
            entry = WindowsThreadEntry(size=ctypes.sizeof(WindowsThreadEntry))
            first = kernel.Thread32First
            following = kernel.Thread32Next
            first.argtypes = following.argtypes = (
                wintypes.HANDLE,
                ctypes.POINTER(WindowsThreadEntry),
            )
            first.restype = following.restype = wintypes.BOOL
            available = first(snapshot, ctypes.byref(entry))
            while available:
                if entry.owner_process_id == process_id:
                    if thread_id is not None:
                        raise ProcessError("The suspended child has ambiguous initial threads.")
                    thread_id = entry.thread_id
                entry.size = ctypes.sizeof(WindowsThreadEntry)
                available = following(snapshot, ctypes.byref(entry))
            if last_windows_error() != _NO_MORE_FILES:
                raise OSError(
                    last_windows_error(), "The suspended child thread inventory is incomplete."
                )
        finally:
            close_windows_handle(int(snapshot))
        if thread_id is None:
            raise ProcessError("The suspended child has no verifiable initial thread.")
        open_thread = kernel.OpenThread
        open_thread.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        open_thread.restype = wintypes.HANDLE
        thread = open_thread(
            _THREAD_SUSPEND_RESUME | _THREAD_QUERY_LIMITED_INFORMATION, False, thread_id
        )
        if not thread:
            raise OSError(last_windows_error(), "The suspended child thread could not be retained.")
        try:
            owner = kernel.GetProcessIdOfThread
            owner.argtypes = (wintypes.HANDLE,)
            owner.restype = wintypes.DWORD
            wait = kernel.WaitForSingleObject
            wait.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            wait.restype = wintypes.DWORD
            if owner(thread) != process_id or wait(process_handle, 0) != _WAIT_TIMED_OUT_RESULT:
                raise ProcessError("The suspended child identity changed before execution.")
            resume = kernel.ResumeThread
            resume.argtypes = (wintypes.HANDLE,)
            resume.restype = wintypes.DWORD
            previous = resume(thread)
            if previous == _INVALID_RESUME_COUNT:
                raise OSError(last_windows_error(), "The contained child could not be resumed.")
            if previous != 1:
                raise ProcessError("The child was not held suspended until containment.")
        finally:
            close_windows_handle(int(thread))

    def terminate(self) -> None:
        terminate = load_kernel32().TerminateJobObject
        terminate.argtypes = (wintypes.HANDLE, wintypes.UINT)
        terminate.restype = wintypes.BOOL
        if not terminate(self._handle, 1):
            raise OSError(
                last_windows_error(), "The contained process tree could not be terminated."
            )

    def active_processes(self) -> int:
        information = WindowsJobAccountingInformation()
        query = load_kernel32().QueryInformationJobObject
        query.argtypes = (
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        )
        query.restype = wintypes.BOOL
        if not query(
            self._handle,
            _JOB_ACCOUNTING_INFORMATION,
            ctypes.byref(information),
            ctypes.sizeof(information),
            None,
        ):
            raise OSError(
                last_windows_error(), "Contained process-tree exit could not be verified."
            )
        return int(information.ActiveProcesses)

    def terminate_and_wait(self, deadline: MonotonicDeadline) -> None:
        if self.active_processes():
            self.terminate()
        if not self.wait_for_exit(deadline):
            raise ProcessError(
                "The contained process tree did not verify exit before its deadline."
            )

    def wait_for_exit(
        self,
        deadline: MonotonicDeadline,
        cancellation_token: CancellationTokenProtocol | None = None,
        check_communication: Callable[[], None] | None = None,
    ) -> bool:
        while self.active_processes():
            if check_communication is not None:
                check_communication()
            if cancellation_token is not None:
                cancellation_token.raise_if_cancelled()
            remaining = deadline.remaining_seconds()
            if remaining <= 0:
                return False
            sleep_seconds(min(MODERATE_DELAY_SEC, remaining))
        return True
