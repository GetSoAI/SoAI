"""SoAI - Database schema upgrade entrypoint for updater hooks [backend/database/migrations/runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import logging
import os
import sqlite3

from core.bootstrap.lock import acquire_interprocess_lock
from core.errors.exceptions import StateError, ValidationError
from core.sqlite.connections import connect_existing_sqlite_file
from core.sqlite.file_permissions import secure_sqlite_file_permissions
from core.sqlite.policy import SQLITE_WRITE_PRAGMAS, configure_sqlite_connection
from core.tasks.type_catalog import TaskTypeCatalog
from database.migrations.runner import upgrade_database_schema_to_current
from database.schema_creation import require_initialized_database
from database.schema_version import CURRENT_DATABASE_SCHEMA_VERSION

__all__ = ("upgrade_database_path", "validate_initialized_database_path")


def validate_initialized_database_path(db_path: str | None) -> None:
    if db_path is None or not db_path.strip():
        raise ValidationError("db_path must be a non-empty string.")
    try:
        connection = connect_existing_sqlite_file(
            os.path.abspath(db_path), read_only=True, timeout=60.0
        )
        try:
            connection.execute("PRAGMA query_only = ON")
            require_initialized_database(connection)
        finally:
            connection.close()
    except sqlite3.Error as exception:
        raise StateError("Database preflight could not inspect persisted state.") from exception


def upgrade_database_path(
    *,
    db_path: str,
    lock_path: str,
    logger: logging.Logger,
    task_catalog: TaskTypeCatalog,
) -> tuple[int, int]:
    if not db_path.strip():
        raise ValidationError("db_path must be a non-empty string.")
    if not lock_path.strip():
        raise ValidationError("lock_path must be a non-empty string.")
    with acquire_interprocess_lock(lock_path, timeout_sec=60.0):
        validate_initialized_database_path(db_path)
        secure_sqlite_file_permissions(db_path)
        connection = connect_existing_sqlite_file(
            db_path, read_only=False, timeout=60.0, isolation_level="DEFERRED"
        )
        try:
            configure_sqlite_connection(connection, SQLITE_WRITE_PRAGMAS)
            from_version, _ = upgrade_database_schema_to_current(
                connection,
                logger=logger,
                task_catalog=task_catalog,
            )
            connection.commit()
        finally:
            connection.close()
            secure_sqlite_file_permissions(db_path)
    return (from_version, CURRENT_DATABASE_SCHEMA_VERSION)
