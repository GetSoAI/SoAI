"""SoAI - Non-mutating initial-user database inspection [backend/database/initial_user_preflight.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass

from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import ConflictError, StateError
from core.files.file_identity import FileIdentity
from core.filesystem.path_coercion import normalize_filesystem_path
from core.meta.soai_v1_contract import SOAI_DATABASE_APPLICATION_ID
from core.sqlite.connections import connect_sqlite
from core.sqlite.integrity import inspect_sqlite_integrity
from core.sqlite.policy import resolve_sqlite_database_target
from core.state.errors import DatabaseMissingError
from core.tasks.type_catalog import TaskTypeCatalog
from core.timing.constants import EXTENDED_TIMEOUT_SEC
from database.application_identity import read_database_application_id
from database.current_schema_validation import validate_current_database_schema
from database.repositories.users.initial_user_provisioning import (
    sync_require_initial_user_eligibility,
)
from database.schema_version import CURRENT_DATABASE_SCHEMA_VERSION, read_database_schema_version


@dataclass(frozen=True, slots=True)
class InitialUserDatabaseSnapshot:
    identity: FileIdentity


def require_no_database_sidecars(database_path: str) -> None:
    if any(
        os.path.lexists(normalize_filesystem_path(f"{database_path}{suffix}"))
        for suffix in ("-wal", "-shm", "-journal")
    ):
        raise ConflictError(
            "Database recovery files exist. Complete a clean shutdown or the supported repair workflow before provisioning; preserve the recovery files."
        )


def _database_identity(database_path: str) -> FileIdentity | None:
    try:
        information = os.stat(normalize_filesystem_path(database_path), follow_symlinks=False)
    except FileNotFoundError:
        return None
    identity = FileIdentity.from_stat(information)
    if not identity.is_regular_file or information.st_nlink != 1:
        raise StateError("Provisioning requires an exclusively linked regular database file.")
    return identity


def require_unchanged_initial_database(
    database_path: str, snapshot: InitialUserDatabaseSnapshot
) -> None:
    require_no_database_sidecars(database_path)
    current = _database_identity(database_path)
    if current is not None and snapshot.identity.matches_descriptor_snapshot(current):
        return
    raise ConflictError(
        "Database changed during provisioning. Nothing was submitted; inspect it and retry."
    )


def inspect_initial_user_database(
    database_path: str, *, edition: str, task_catalog: TaskTypeCatalog
) -> InitialUserDatabaseSnapshot:
    require_no_database_sidecars(database_path)
    identity = _database_identity(database_path)
    if identity is None:
        raise DatabaseMissingError(
            "Provisioning requires the installed SoAI database.",
            details={"database_path": database_path},
        )
    target, uri = resolve_sqlite_database_target(
        database_path, is_shared_memory_mode=False, read_only=True, immutable=True
    )
    deadline = deadline_after(EXTENDED_TIMEOUT_SEC)
    connection = connect_sqlite(target, timeout=EXTENDED_TIMEOUT_SEC, uri=uri)
    try:
        connection.row_factory = sqlite3.Row
        connection.set_progress_handler(lambda: int(deadline.expired()), 1000)
        connection.execute("PRAGMA query_only = ON")
        application_id = read_database_application_id(connection)
        version = read_database_schema_version(connection)
        if version == 0 and application_id in {0, SOAI_DATABASE_APPLICATION_ID}:
            raise StateError(
                "Database is not initialized. Install SoAI or restore a verified backup before provisioning; preserve the file."
            )
        if application_id != SOAI_DATABASE_APPLICATION_ID:
            raise StateError(
                "Database belongs to another application. Preserve it and correct the configuration."
            )
        if version != CURRENT_DATABASE_SCHEMA_VERSION:
            raise ConflictError(
                "Database schema is not current. Use the installed edition's upgrade or repair workflow first."
            )
        validate_current_database_schema(connection, task_catalog, repair_future_sessions=False)
        integrity_state = inspect_sqlite_integrity(connection)
        if integrity_state == "corrupt":
            raise StateError(
                "Database integrity verification failed. Preserve it and restore a verified backup."
            )
        if integrity_state == "invalid_references":
            raise StateError(
                "Database has invalid references. Preserve it and use database recovery."
            )
        sync_require_initial_user_eligibility(connection, edition)
        snapshot = InitialUserDatabaseSnapshot(identity)
    finally:
        connection.close()
    require_unchanged_initial_database(database_path, snapshot)
    return snapshot


__all__ = (
    "InitialUserDatabaseSnapshot",
    "inspect_initial_user_database",
    "require_no_database_sidecars",
    "require_unchanged_initial_database",
)
