"""SoAI - Windows filesystem access controls [backend/core/filesystem/windows_access_control.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import ntpath
import struct
import sys
from collections.abc import Generator
from contextlib import contextmanager
from ctypes import wintypes

from core.errors.exceptions import SecurityError, StateError
from core.files.windows_handle_operations import close_windows_handle
from core.filesystem.path_coercion import normalize_filesystem_path
from core.system.windows_ctypes import last_windows_error, load_kernel32, load_windows_library

__all__ = (
    "copy_windows_discretionary_acl",
    "private_windows_security_descriptor",
    "require_protected_windows_write_access",
)

_FILE_OBJECT = 1
_DACL_SECURITY_INFORMATION = 4


def _sid_text(sid: ctypes.c_void_p) -> str:
    library = load_windows_library("advapi32", use_last_error=True)
    convert = library.ConvertSidToStringSidW
    convert.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
    convert.restype = wintypes.BOOL
    output = ctypes.c_void_p()
    if not convert(sid, ctypes.byref(output)):
        raise SecurityError("Windows path identity could not be inspected.")
    try:
        return ctypes.wstring_at(output)
    finally:
        kernel = load_kernel32()
        kernel.LocalFree.argtypes = (ctypes.c_void_p,)
        kernel.LocalFree.restype = ctypes.c_void_p
        if kernel.LocalFree(output):
            raise StateError("Windows identity allocation could not be released.")


def _current_user_sid() -> str:
    kernel = load_kernel32()
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    library = load_windows_library("advapi32", use_last_error=True)
    token = wintypes.HANDLE()
    open_token = library.OpenProcessToken
    open_token.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
    open_token.restype = wintypes.BOOL
    if not open_token(kernel.GetCurrentProcess(), 8, ctypes.byref(token)) or token.value is None:
        raise SecurityError("Windows process identity cannot be verified.")
    try:
        query = library.GetTokenInformation
        query.argtypes = (
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        )
        query.restype = wintypes.BOOL
        needed = wintypes.DWORD()
        query(token, 1, None, 0, ctypes.byref(needed))
        if needed.value == 0 or needed.value > 65536:
            raise SecurityError("Windows process identity size is invalid.")
        buffer = ctypes.create_string_buffer(needed.value)
        if not query(token, 1, buffer, needed, ctypes.byref(needed)):
            raise SecurityError("Windows process identity could not be read.")
        address = ctypes.c_void_p.from_buffer(buffer)
        return _sid_text(address)
    finally:
        close_windows_handle(int(token.value))


def require_protected_windows_write_access(path: str, *, ancestor: bool = False) -> None:
    library = load_windows_library("advapi32", use_last_error=True)
    descriptor = ctypes.c_void_p()
    owner = ctypes.c_void_p()
    acl = ctypes.c_void_p()
    query = library.GetNamedSecurityInfoW
    query.argtypes = (
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    )
    query.restype = wintypes.DWORD
    error = query(
        normalize_filesystem_path(path),
        _FILE_OBJECT,
        5,
        ctypes.byref(owner),
        None,
        ctypes.byref(acl),
        None,
        ctypes.byref(descriptor),
    )
    if error:
        raise SecurityError("Windows path access controls could not be inspected.")
    try:
        trusted = {
            "S-1-5-18",
            "S-1-5-32-544",
            _current_user_sid(),
            "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464",
        }
        if not owner.value or _sid_text(owner) not in trusted or not acl.value:
            raise SecurityError("Windows path is not owned and protected by a trusted principal.")
        valid_acl = library.IsValidAcl
        valid_acl.argtypes = (ctypes.c_void_p,)
        valid_acl.restype = wintypes.BOOL
        if not valid_acl(acl):
            raise SecurityError("Windows path has invalid access controls.")
        ace_count = struct.unpack_from("<H", ctypes.string_at(acl, 8), 4)[0]
        get_ace = library.GetAce
        get_ace.argtypes = (ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))
        get_ace.restype = wintypes.BOOL
        volume_root = ancestor and ntpath.dirname(ntpath.normpath(path)) == ntpath.normpath(path)
        write_mask = 0x500C0040 if volume_root else 0x500D0040 if ancestor else 0x500D0156
        for index in range(ace_count):
            entry = ctypes.c_void_p()
            if not get_ace(acl, index, ctypes.byref(entry)) or entry.value is None:
                raise SecurityError("Windows path access entry could not be inspected.")
            entry_type, flags, size = struct.unpack("<BBH", ctypes.string_at(entry, 4))
            if flags & 8 or entry_type == 1:
                continue
            if entry_type != 0 or size < 12:
                raise SecurityError("Windows path has access controls that cannot be verified.")
            mask = struct.unpack("<I", ctypes.string_at(entry.value + 4, 4))[0]
            if mask & write_mask and _sid_text(ctypes.c_void_p(entry.value + 8)) not in trusted:
                raise SecurityError(
                    "Windows path permits modification by another principal. Correct its access controls before provisioning."
                )
    finally:
        kernel = load_kernel32()
        kernel.LocalFree.argtypes = (ctypes.c_void_p,)
        kernel.LocalFree.restype = ctypes.c_void_p
        if kernel.LocalFree(descriptor):
            raise StateError("Windows path access-control allocation could not be released.")


def copy_windows_discretionary_acl(source: str, destination: str) -> None:
    if sys.platform != "win32":
        raise StateError("Windows access-control copying requires Windows.")
    source = normalize_filesystem_path(source)
    destination = normalize_filesystem_path(destination)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    get_security = security.GetNamedSecurityInfoW
    get_security.argtypes = (
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    )
    get_security.restype = wintypes.DWORD
    set_security = security.SetFileSecurityW
    set_security.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p)
    set_security.restype = wintypes.BOOL
    kernel32 = load_kernel32()
    free_descriptor = kernel32.LocalFree
    free_descriptor.argtypes = (ctypes.c_void_p,)
    free_descriptor.restype = ctypes.c_void_p
    descriptor = ctypes.c_void_p()
    error_number = get_security(
        source,
        _FILE_OBJECT,
        _DACL_SECURITY_INFORMATION,
        None,
        None,
        None,
        None,
        ctypes.byref(descriptor),
    )
    if error_number:
        raise OSError(error_number, "Could not read Windows entry access controls.", source)
    try:
        if not set_security(destination, _DACL_SECURITY_INFORMATION, descriptor):
            error_number = last_windows_error()
            raise OSError(
                error_number, "Could not preserve Windows entry access controls.", destination
            )
    finally:
        if free_descriptor(descriptor):
            release_error = OSError(
                last_windows_error(), "Could not release Windows security descriptor."
            )
            primary_exception = sys.exception()
            if primary_exception is not None:
                primary_exception.add_note(str(release_error))
            else:
                raise release_error


@contextmanager
def private_windows_security_descriptor() -> Generator[ctypes.c_void_p]:
    library = load_windows_library("advapi32")
    convert = library.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = (
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    )
    convert.restype = ctypes.c_int32
    descriptor = ctypes.c_void_p()
    if not convert("D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)", 1, ctypes.byref(descriptor), None):
        raise OSError(last_windows_error(), "Private staging security could not be created.")
    try:
        yield descriptor
    finally:
        library = load_kernel32()
        free = library.LocalFree
        free.argtypes = (ctypes.c_void_p,)
        free.restype = ctypes.c_void_p
        if free(descriptor):
            exception = OSError(
                last_windows_error(), "Private staging security could not be released."
            )
            primary = sys.exception()
            if primary is None:
                raise exception
            primary.add_note(str(exception))
