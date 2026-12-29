"""SoAI - Windows values kept until the next restart [backend/core/system/windows_restart_memory.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from ctypes import wintypes

from core.errors.exceptions import StateError
from core.system.windows_ctypes import load_windows_library

__all__ = ("remember_until_restart",)

_CURRENT_USER = -0x7FFFFFFF
_KEY = "Software\\SoAI until restart"
_VOLATILE = 1
_QUERY_AND_SET = 0x3
_TEXT = 1
_TEXT_ONLY = 0x2
_MAXIMUM_CHARACTERS = 4096
_NOT_FOUND = 2


def remember_until_restart(name: str, value: str) -> str:
    registry = load_windows_library("advapi32")
    handle = wintypes.HKEY()
    _require_success(
        registry.RegCreateKeyExW(
            wintypes.HKEY(_CURRENT_USER),
            _KEY,
            0,
            None,
            _VOLATILE,
            _QUERY_AND_SET,
            None,
            ctypes.byref(handle),
            None,
        )
    )
    try:
        stored = ctypes.create_unicode_buffer(_MAXIMUM_CHARACTERS)
        size = wintypes.DWORD(ctypes.sizeof(stored))
        status = registry.RegGetValueW(
            handle, None, name, _TEXT_ONLY, None, stored, ctypes.byref(size)
        )
        if status != _NOT_FOUND:
            _require_success(status)
            return stored.value
        text = ctypes.create_unicode_buffer(value)
        _require_success(registry.RegSetValueExW(handle, name, 0, _TEXT, text, ctypes.sizeof(text)))
        return value
    finally:
        registry.RegCloseKey(handle)


def _require_success(status: int) -> None:
    if status != 0:
        raise StateError(
            "Windows could not keep a value until the next restart.",
            details={"native_status": status},
        )
