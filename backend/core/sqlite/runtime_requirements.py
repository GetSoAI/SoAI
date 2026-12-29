"""SoAI - SQLite runtime safety requirements [backend/core/sqlite/runtime_requirements.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = ("MINIMUM_SAFE_SQLITE_VERSION", "format_sqlite_version")

MINIMUM_SAFE_SQLITE_VERSION: tuple[int, int, int] = (3, 51, 3)


def format_sqlite_version(version: tuple[int, ...]) -> str:
    return ".".join(str(component) for component in version)
