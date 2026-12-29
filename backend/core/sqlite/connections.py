"""SoAI - Shared sqlite3 connection policy [backend/core/sqlite/connections.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sqlite3
from typing import TYPE_CHECKING, Literal

from core.sqlite.policy import resolve_sqlite_database_target
from core.sqlite.runtime import require_safe_sqlite_runtime
from core.state.errors import DatabaseMissingError
from core.studio.history_search import fold_studio_search

if TYPE_CHECKING:
    type IsolationLevel = Literal["DEFERRED", "EXCLUSIVE", "IMMEDIATE"] | None

__all__ = ("connect_existing_sqlite_file", "connect_sqlite")


def _require_existing_sqlite_database_file(db_path: str, *, uri: bool) -> None:
    if uri or db_path == ":memory:" or db_path.startswith("file:"):
        return
    if os.path.isfile(db_path):
        return
    raise sqlite3.OperationalError(f"SQLite database file does not exist: {db_path}")


def connect_sqlite(
    db_path: str,
    *,
    timeout: float,
    isolation_level: IsolationLevel = "DEFERRED",
    uri: bool = False,
    check_same_thread: bool = True,
    must_exist: bool = True,
) -> sqlite3.Connection:
    require_safe_sqlite_runtime()
    if must_exist:
        _require_existing_sqlite_database_file(db_path, uri=bool(uri))
    connection = sqlite3.connect(
        db_path,
        timeout=float(timeout),
        isolation_level=isolation_level,
        uri=bool(uri),
        check_same_thread=bool(check_same_thread),
    )
    connection.create_function("studio_fold", 1, fold_studio_search, deterministic=True)
    return connection


def connect_existing_sqlite_file(
    db_path: str,
    *,
    read_only: bool,
    timeout: float,
    isolation_level: IsolationLevel = None,
    check_same_thread: bool = True,
) -> sqlite3.Connection:
    database_target, use_uri = resolve_sqlite_database_target(
        db_path,
        is_shared_memory_mode=False,
        read_only=read_only,
        require_existing=True,
    )
    try:
        return connect_sqlite(
            database_target,
            timeout=timeout,
            isolation_level=isolation_level,
            uri=use_uri,
            check_same_thread=check_same_thread,
        )
    except sqlite3.OperationalError as exception:
        if os.path.lexists(db_path):
            raise
        raise DatabaseMissingError(
            "SQLite database file does not exist.",
            details={"database_path": db_path},
        ) from exception
