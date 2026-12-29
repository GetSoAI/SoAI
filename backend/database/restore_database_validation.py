"""SoAI - Backup restore database preparation and acceptance [backend/database/restore_database_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.sqlite.connections import connect_existing_sqlite_file
from core.sqlite.integrity import inspect_sqlite_integrity
from core.sqlite.policy import SQLITE_BASE_PRAGMAS, configure_sqlite_connection
from core.tasks.type_catalog import TaskTypeCatalog
from database.core.sqlite_restore_gate import (
    SQLITE_RESTORE_GATE_BUSY_TIMEOUT_SECONDS,
    require_rollback_journal_mode,
)
from database.current_schema_validation import validate_current_database_schema
from database.migrations.runner import upgrade_database_schema_to_current
from database.schema_creation import require_initialized_database
from database.schema_version import CURRENT_DATABASE_SCHEMA_VERSION

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol

__all__ = (
    "sync_prepare_staged_restore_database",
    "sync_validate_installed_database",
)


def _require_restorable_staged_database(
    connection: sqlite3.Connection,
    *,
    logger: LoggerProtocol,
    task_catalog: TaskTypeCatalog,
) -> None:
    require_rollback_journal_mode(connection)
    configure_sqlite_connection(connection, SQLITE_BASE_PRAGMAS)
    require_initialized_database(connection)
    integrity_state = inspect_sqlite_integrity(connection)
    if integrity_state == "corrupt":
        raise ValidationError("The backup database failed its SQLite integrity check.")
    if integrity_state == "invalid_references":
        raise ValidationError("The backup database contains invalid references.")
    upgrade_database_schema_to_current(connection, logger=logger, task_catalog=task_catalog)


def sync_prepare_staged_restore_database(
    staging_path: str,
    *,
    logger: LoggerProtocol,
    task_catalog: TaskTypeCatalog,
) -> None:
    try:
        connection = connect_existing_sqlite_file(
            staging_path,
            read_only=False,
            timeout=SQLITE_RESTORE_GATE_BUSY_TIMEOUT_SECONDS,
        )
        try:
            _require_restorable_staged_database(
                connection,
                logger=logger,
                task_catalog=task_catalog,
            )
        finally:
            connection.close()
    except StateError as exception:
        raise ValidationError(
            f"The backup database cannot be restored: {exception.message}",
            details=exception.details,
            cause=exception,
        ) from exception
    except sqlite3.DatabaseError as exception:
        if isinstance(exception, sqlite3.OperationalError):
            raise StateError(
                "The backup database could not be prepared for restore.",
                cause=exception,
            ) from exception
        raise ValidationError(
            "The backup database is not a readable SQLite database.",
            cause=exception,
        ) from exception


def sync_validate_installed_database(
    connection: sqlite3.Connection,
    task_catalog: TaskTypeCatalog,
) -> None:
    if require_initialized_database(connection) != CURRENT_DATABASE_SCHEMA_VERSION:
        raise StateError("The restored database is not at the current schema version.")
    validate_current_database_schema(connection, task_catalog, repair_future_sessions=False)
