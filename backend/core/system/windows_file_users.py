"""SoAI - Native Windows file-use checks before runtime replacement [backend/core/system/windows_file_users.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from collections.abc import Sequence

from core.errors.exceptions import StateError
from core.system.windows_ctypes import load_windows_system_library

__all__ = ("require_no_windows_file_users",)


class _ProcessIdentity(ctypes.Structure):
    _fields_ = (
        ("process_id", ctypes.c_uint32),
        ("started_low", ctypes.c_uint32),
        ("started_high", ctypes.c_uint32),
    )


class _ProcessInformation(ctypes.Structure):
    _fields_ = (
        ("process", _ProcessIdentity),
        ("application_name", ctypes.c_wchar * 256),
        ("service_name", ctypes.c_wchar * 64),
        ("application_type", ctypes.c_int32),
        ("status", ctypes.c_uint32),
        ("session_id", ctypes.c_uint32),
        ("restartable", ctypes.c_int32),
    )


def _restart_manager() -> ctypes.CDLL:
    library = load_windows_system_library("Rstrtmgr.dll")
    library.RmStartSession.argtypes = (
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_uint32,
        ctypes.c_wchar_p,
    )
    library.RmStartSession.restype = ctypes.c_uint32
    library.RmRegisterResources.argtypes = (
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_wchar_p),
        ctypes.c_uint32,
        ctypes.POINTER(_ProcessIdentity),
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_wchar_p),
    )
    library.RmRegisterResources.restype = ctypes.c_uint32
    library.RmGetList.argtypes = (
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(_ProcessInformation),
        ctypes.POINTER(ctypes.c_uint32),
    )
    library.RmGetList.restype = ctypes.c_uint32
    library.RmEndSession.argtypes = (ctypes.c_uint32,)
    library.RmEndSession.restype = ctypes.c_uint32
    return library


def _require_unused_resources(library: ctypes.CDLL, session: int) -> None:
    needed = ctypes.c_uint32()
    count = ctypes.c_uint32()
    reboot_reasons = ctypes.c_uint32()
    result = library.RmGetList(
        session, ctypes.byref(needed), ctypes.byref(count), None, ctypes.byref(reboot_reasons)
    )
    if result == 0 and not needed.value and not count.value and not reboot_reasons.value:
        return
    if result != 234:
        raise StateError(
            "Windows runtime file use could not be verified. Preserve it and use native repair."
        )
    for _attempt in range(2):
        if not 0 < needed.value <= 4096:
            raise StateError(
                "Windows runtime file-use evidence exceeds its bounded inspection limit."
            )
        applications = (_ProcessInformation * needed.value)()
        count.value = len(applications)
        result = library.RmGetList(
            session,
            ctypes.byref(needed),
            ctypes.byref(count),
            applications,
            ctypes.byref(reboot_reasons),
        )
        if result == 234:
            continue
        if result != 0 or count.value > len(applications):
            raise StateError(
                "Windows runtime file use could not be verified. Preserve it and use native repair."
            )
        if count.value or reboot_reasons.value:
            raise StateError(
                "A running process still uses the Python runtime library. Exit SoAI and its waiting Python launchers, then use the Windows installer to repair it.",
                details={
                    "process_ids": [
                        entry.process.process_id for entry in applications[: count.value]
                    ]
                },
            )
        return
    raise StateError(
        "Windows runtime file users changed during inspection. Retry native repair after they exit."
    )


def require_no_windows_file_users(paths: Sequence[str]) -> None:
    if not paths:
        raise StateError("Runtime replacement requires explicit resource paths.")
    library = _restart_manager()
    session = ctypes.c_uint32()
    key = ctypes.create_unicode_buffer(33)
    result = library.RmStartSession(ctypes.byref(session), 0, key)
    if result != 0:
        raise StateError("Windows runtime file-use inspection is unavailable. Use native repair.")
    try:
        resources = (ctypes.c_wchar_p * len(paths))(*paths)
        result = library.RmRegisterResources(session.value, len(paths), resources, 0, None, 0, None)
        if result != 0:
            raise StateError(
                "Windows runtime resources could not be inspected. Preserve them and use native repair."
            )
        _require_unused_resources(library, session.value)
    finally:
        if library.RmEndSession(session.value) != 0:
            raise StateError(
                "Windows runtime file-use inspection did not close correctly. Retry native repair."
            )
