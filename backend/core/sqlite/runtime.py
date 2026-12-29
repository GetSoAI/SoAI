"""SoAI - SQLite runtime version safety contract [backend/core/sqlite/runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.errors.exceptions import ConfigurationError
from core.sqlite.runtime_requirements import MINIMUM_SAFE_SQLITE_VERSION, format_sqlite_version

__all__ = ("require_safe_sqlite_runtime",)


def require_safe_sqlite_runtime() -> None:
    installed_version = tuple(int(component) for component in sqlite3.sqlite_version_info)
    if installed_version >= MINIMUM_SAFE_SQLITE_VERSION:
        return
    installed_version_text = format_sqlite_version(installed_version)
    minimum_version_text = format_sqlite_version(MINIMUM_SAFE_SQLITE_VERSION)
    raise ConfigurationError(
        f"SQLite {installed_version_text} is unsafe for concurrent WAL access. SQLite {minimum_version_text} or newer is required.",
    )
