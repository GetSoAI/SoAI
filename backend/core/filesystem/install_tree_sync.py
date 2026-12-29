"""SoAI - Durable filesystem barriers for complete installation trees [backend/core/filesystem/install_tree_sync.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import ntpath
import os
import sys
from ctypes import wintypes

from core.files.directory_descriptor_scope import open_secure_directory_descriptor
from core.files.windows_handle_operations import close_windows_path_resources
from core.filesystem.file_sync import fsync_install_entry
from core.filesystem.path_coercion import (
    normalize_filesystem_path,
    remove_windows_path_namespace,
)
from core.platform.os import is_linux, is_windows
from core.system.privileges import is_admin
from core.system.windows_ctypes import last_windows_error, load_kernel32

__all__ = ("fsync_install_tree",)


def _linux_reports_filesystem_writeback_errors() -> bool:
    components = os.uname().release.split(".", 2)
    return (
        len(components) >= 2
        and components[0].isdigit()
        and components[1].isdigit()
        and (int(components[0]), int(components[1])) >= (5, 8)
    )


def _fsync_linux_filesystem(path: str) -> None:
    library = ctypes.CDLL(None, use_errno=True)
    sync_filesystem = library.syncfs
    sync_filesystem.argtypes = (ctypes.c_int,)
    sync_filesystem.restype = ctypes.c_int
    with open_secure_directory_descriptor(
        path, unsupported_message="Installation filesystem synchronization requires POSIX."
    ) as descriptor:
        if sync_filesystem(descriptor) != 0:
            error_number = ctypes.get_errno()
            raise OSError(error_number, os.strerror(error_number), path)


def _fsync_windows_volume(path: str) -> None:
    kernel = load_kernel32()
    volume_path = ctypes.create_unicode_buffer(32768)
    resolve_path = kernel.GetVolumePathNameW
    resolve_path.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    resolve_path.restype = wintypes.BOOL
    if not resolve_path(path, volume_path, len(volume_path)):
        error_number = last_windows_error()
        raise OSError(
            error_number, "Installation volume could not be resolved.", path, error_number
        )
    volume_name = ctypes.create_unicode_buffer(32768)
    resolve_name = kernel.GetVolumeNameForVolumeMountPointW
    resolve_name.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    resolve_name.restype = wintypes.BOOL
    if not resolve_name(volume_path.value, volume_name, len(volume_name)):
        error_number = last_windows_error()
        raise OSError(
            error_number, "Installation volume identity is unavailable.", path, error_number
        )
    create_file = kernel.CreateFileW
    create_file.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    create_file.restype = wintypes.HANDLE
    handle = create_file(volume_name.value.rstrip("\\"), 0x40000000, 3, None, 3, 0, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        error_number = last_windows_error()
        raise OSError(
            error_number,
            "Installation volume cannot be opened for synchronization.",
            path,
            error_number,
        )
    handles = [int(handle)]
    try:
        flush_volume = kernel.FlushFileBuffers
        flush_volume.argtypes = (wintypes.HANDLE,)
        flush_volume.restype = wintypes.BOOL
        if not flush_volume(handle):
            error_number = last_windows_error()
            raise OSError(
                error_number, "Installation volume synchronization failed.", path, error_number
            )
    finally:
        close_windows_path_resources(
            handles, leaf_file_descriptor=-1, primary_exception=sys.exception()
        )


def fsync_install_tree(path: str) -> None:
    path = normalize_filesystem_path(path)
    if os.path.islink(path) or not os.path.isdir(path):
        fsync_install_entry(path)
        return
    if is_linux() and _linux_reports_filesystem_writeback_errors():
        _fsync_linux_filesystem(path)
    elif (
        is_windows()
        and is_admin()
        and not ntpath.splitdrive(remove_windows_path_namespace(path))[0].startswith("\\\\")
    ):
        _fsync_windows_volume(path)
    else:
        fsync_install_entry(path)
