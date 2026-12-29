"""SoAI - Bounded raw standard-input reads through EOF [backend/core/system/stdin_input.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import os
import stat
import sys
from ctypes import wintypes

from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import ValidationError
from core.system.windows_ctypes import last_windows_error, load_kernel32
from core.timing.constants import SHORT_POLL_INTERVAL_SEC
from core.timing.sleep import sleep_seconds

if sys.platform == "win32":
    import msvcrt

    def _windows_read_available(descriptor: int, maximum_bytes: int) -> bytes | None:
        kernel = load_kernel32()
        available = wintypes.DWORD()
        peek_pipe = kernel.PeekNamedPipe
        peek_pipe.argtypes = (
            wintypes.HANDLE,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.c_void_p,
        )
        peek_pipe.restype = wintypes.BOOL
        handle = msvcrt.get_osfhandle(descriptor)
        if not peek_pipe(handle, None, 0, None, ctypes.byref(available), None):
            error = last_windows_error()
            if error in {109, 233}:
                return b""
            raise OSError(error, "Standard-input pipe could not be inspected.")
        if available.value == 0:
            return None
        return os.read(descriptor, min(available.value, maximum_bytes))

else:
    import select


def read_stdin_bytes_through_eof(*, maximum_bytes: int, timeout_seconds: float) -> bytes:
    descriptor = sys.stdin.fileno()
    if os.isatty(descriptor):
        raise ValidationError(
            "Password stdin requires a redirected UTF-8 pipe or file, not a terminal."
        )
    information = os.fstat(descriptor)
    regular_file = stat.S_ISREG(information.st_mode)
    if not regular_file and not stat.S_ISFIFO(information.st_mode):
        raise ValidationError("Standard input must be a pipe or a regular file.")
    deadline = deadline_after(timeout_seconds)
    previous_mode: int | None = None
    if sys.platform == "win32":
        previous_mode = msvcrt.setmode(descriptor, os.O_BINARY)
    chunks: list[bytes] = []
    size = 0
    try:
        while True:
            if deadline.expired():
                raise ValidationError(
                    "Password input timed out. Close the producer after one UTF-8 value."
                )
            remaining_bytes = maximum_bytes + 1 - size
            if regular_file:
                chunk = os.read(descriptor, remaining_bytes)
            elif sys.platform == "win32":
                chunk = _windows_read_available(descriptor, remaining_bytes)
                if chunk is None:
                    sleep_seconds(min(SHORT_POLL_INTERVAL_SEC, deadline.remaining_seconds()))
                    continue
            else:
                ready, _, _ = select.select([descriptor], [], [], deadline.remaining_seconds())
                if not ready:
                    continue
                chunk = os.read(descriptor, remaining_bytes)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
            size += len(chunk)
            if size > maximum_bytes:
                raise ValidationError("Password input exceeds the UTF-8 byte limit.")
    finally:
        if sys.platform == "win32" and previous_mode is not None:
            msvcrt.setmode(descriptor, previous_mode)


__all__ = ("read_stdin_bytes_through_eof",)
