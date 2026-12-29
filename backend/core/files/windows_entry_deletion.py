"""SoAI - Identity-bound Windows deletion and readonly reconciliation [backend/core/files/windows_entry_deletion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import sys
from struct import calcsize

from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import StateError
from core.files.windows_directory_operations import (
    open_relative_windows_entry,
    raise_windows_status,
    windows_directory_identity,
)
from core.files.windows_handle_operations import (
    close_windows_path_resources,
    query_windows_handle_attributes,
)
from core.filesystem.windows_sharing_conflicts import (
    ORDINARY_FILESYSTEM_SECONDS,
    retry_windows_sharing_conflicts,
)
from core.system.windows_ctypes import load_windows_library

__all__ = ("remove_windows_owned_entry", "mark_windows_entry_handle_for_deletion")


def mark_windows_entry_handle_for_deletion(handle: int) -> None:
    remove = load_windows_library("ntdll").NtSetInformationFile
    remove.argtypes = (
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_int32,
    )
    remove.restype = ctypes.c_int32
    status = ctypes.create_string_buffer(calcsize("@PP"))
    readonly = bool(query_windows_handle_attributes(handle) & 1)
    disposition = ctypes.c_uint32(0x11) if readonly else ctypes.c_ubyte(1)
    raise_windows_status(
        int(
            remove(
                handle,
                ctypes.byref(status),
                ctypes.byref(disposition),
                ctypes.sizeof(disposition),
                64 if readonly else 13,
            )
        )
    )


def remove_windows_owned_entry(
    parent_handle: int,
    name: str,
    *,
    directory: bool,
    expected_identity: tuple[int, int] | None = None,
    deadline: MonotonicDeadline | None = None,
    cancellation: CancellationTokenProtocol | None = None,
) -> None:
    expected_parent = windows_directory_identity(parent_handle)
    expected_entry = expected_identity
    opened = False
    bounded_deadline = deadline or deadline_after(ORDINARY_FILESYSTEM_SECONDS)

    def open_owned(*, write_attributes: bool = False) -> int:
        nonlocal expected_entry, opened
        handle = open_relative_windows_entry(
            parent_handle, name, directory=directory, delete=True, write_attributes=write_attributes
        )
        accepted = False
        try:
            identity = windows_directory_identity(handle)
            if expected_entry is not None and identity != expected_entry:
                raise StateError("Anchored cleanup entry identity changed.")
            expected_entry = identity
            opened = True
            accepted = True
            return handle
        finally:
            if not accepted:
                close_windows_path_resources(
                    [handle], leaf_file_descriptor=-1, primary_exception=sys.exception()
                )

    def remove_or_reconcile() -> None:
        handle = -1
        try:
            handle = open_owned()
            if query_windows_handle_attributes(handle) & 1:
                original, handle = handle, -1
                close_windows_path_resources(
                    [original], leaf_file_descriptor=-1, primary_exception=sys.exception()
                )
                handle = open_owned(write_attributes=True)
            mark_windows_entry_handle_for_deletion(handle)
        except FileNotFoundError:
            if not opened:
                raise
        finally:
            close_windows_path_resources(
                [handle] if handle >= 0 else [],
                leaf_file_descriptor=-1,
                primary_exception=sys.exception(),
            )

    def require_parent_identity() -> None:
        if windows_directory_identity(parent_handle) != expected_parent:
            raise StateError("Anchored cleanup parent changed during contention.")

    retry_windows_sharing_conflicts(
        remove_or_reconcile,
        path=None,
        deadline=lambda: bounded_deadline,
        cancellation=cancellation,
        validate_identity=require_parent_identity,
    )
