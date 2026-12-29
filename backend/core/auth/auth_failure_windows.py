"""SoAI - Fixed authentication failure windows [backend/core/auth/auth_failure_windows.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = ("advance_auth_failure_window", "resolve_auth_failure_throttle")


def advance_auth_failure_window(
    count: int, window_start_ms: int, *, now_ms: int, window_ms: int
) -> tuple[int, int]:
    if now_ms >= window_start_ms + window_ms:
        return (1, now_ms)
    return (count + 1, window_start_ms)


def resolve_auth_failure_throttle(
    count: int, window_start_ms: int, *, max_failures: int, window_ms: int
) -> tuple[bool, int | None]:
    if count >= max_failures:
        return (True, window_start_ms + window_ms)
    return (False, None)
