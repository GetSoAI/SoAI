"""SoAI - Shared SQLite integrity inspection [backend/core/sqlite/integrity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    type SQLiteIntegrityState = Literal["ok", "corrupt", "invalid_references"]

__all__ = ("inspect_sqlite_integrity",)


def inspect_sqlite_integrity(connection: sqlite3.Connection) -> SQLiteIntegrityState:
    rows = connection.execute("PRAGMA integrity_check").fetchall()
    if tuple(row[0] for row in rows) != ("ok",):
        return "corrupt"
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        return "invalid_references"
    return "ok"
