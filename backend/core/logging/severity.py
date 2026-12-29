"""SoAI - Canonical severity policy for scoped Core log streams [backend/core/logging/severity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.logging.formatter_support import resolve_log_level

__all__ = ("CANONICAL_LOG_LEVELS", "canonical_log_level")

CANONICAL_LOG_LEVELS = ("TRACE", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def canonical_log_level(level: int) -> str:
    for name in reversed(CANONICAL_LOG_LEVELS):
        if level >= resolve_log_level(name):
            return name
    return "TRACE"
