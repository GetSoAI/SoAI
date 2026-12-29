"""SoAI - Exclusive SQLite ownership and page transfer for backup restore [backend/database/core/sqlite_restore_gate.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sqlite3

from core.errors.exceptions import StateError
from core.sqlite.connections import connect_existing_sqlite_file, connect_sqlite
from core.sqlite.file_permissions import secure_sqlite_file_permissions

__all__ = (
    "SQLITE_RESTORE_GATE_BUSY_TIMEOUT_SECONDS",
    "require_no_wal_sidecars",
    "require_rollback_journal_mode",
    "sync_open_sqlite_restore_gate",
    "sync_transfer_sqlite_database",
    "sync_write_sqlite_snapshot",
)

SQLITE_RESTORE_GATE_BUSY_TIMEOUT_SECONDS = 5.0
_WAL_SIDECAR_SUFFIXES: tuple[str, ...] = ("-wal", "-shm")


def require_no_wal_sidecars(database_path: str) -> None:
    if any(os.path.lexists(f"{database_path}{suffix}") for suffix in _WAL_SIDECAR_SUFFIXES):
        raise StateError(
            "SQLite write-ahead log files exist beside the database and could belong to a different database lineage. Preserve the database with its -wal and -shm files and the restore journal, then restore a verified backup.",
            details={"database_path": database_path},
        )


def _discard_stale_wal_index(database_path: str) -> None:
    if os.path.lexists(f"{database_path}-wal"):
        return
    try:
        os.remove(f"{database_path}-shm")
    except FileNotFoundError:
        return


def require_rollback_journal_mode(connection: sqlite3.Connection) -> None:
    row = connection.execute("PRAGMA journal_mode = DELETE;").fetchone()
    if row is None or str(row[0]).lower() != "delete":
        raise StateError("SQLite database could not leave write-ahead logging.")


def sync_open_sqlite_restore_gate(
    database_path: str,
    *,
    busy_timeout_seconds: float = SQLITE_RESTORE_GATE_BUSY_TIMEOUT_SECONDS,
) -> sqlite3.Connection:
    connection = connect_existing_sqlite_file(
        database_path,
        read_only=False,
        timeout=busy_timeout_seconds,
        check_same_thread=False,
    )
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA locking_mode = EXCLUSIVE;")
        require_rollback_journal_mode(connection)
        connection.execute("BEGIN EXCLUSIVE;")
        connection.execute("COMMIT;")
        _discard_stale_wal_index(database_path)
        require_no_wal_sidecars(database_path)
    except sqlite3.OperationalError as exception:
        connection.close()
        raise StateError(
            "The database is still in use by another connection, so exclusive restore ownership could not be obtained.",
            details={"database_path": database_path},
            cause=exception,
        ) from exception
    except (sqlite3.Error, StateError):
        connection.close()
        raise
    return connection


def sync_write_sqlite_snapshot(gate: sqlite3.Connection, snapshot_path: str) -> None:
    if os.path.lexists(snapshot_path):
        raise StateError("SQLite restore snapshot destination already exists.")
    secure_sqlite_file_permissions(snapshot_path, create_missing=True)
    snapshot = connect_sqlite(snapshot_path, timeout=SQLITE_RESTORE_GATE_BUSY_TIMEOUT_SECONDS)
    try:
        gate.backup(snapshot)
    finally:
        snapshot.close()
    secure_sqlite_file_permissions(snapshot_path)


def sync_transfer_sqlite_database(source_path: str, gate: sqlite3.Connection) -> None:
    source = connect_existing_sqlite_file(
        source_path,
        read_only=True,
        timeout=SQLITE_RESTORE_GATE_BUSY_TIMEOUT_SECONDS,
    )
    try:
        source.backup(gate)
    finally:
        source.close()
