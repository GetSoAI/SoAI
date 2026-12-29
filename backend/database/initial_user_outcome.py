"""SoAI - Post-quiescence initial-user durable outcome inspection [backend/database/initial_user_outcome.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sqlite3
from typing import Literal

from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import StateError
from core.files.file_identity import FileIdentity
from core.meta.soai_v1_contract import SOAI_DATABASE_APPLICATION_ID
from core.sqlite.connections import connect_sqlite
from core.sqlite.policy import resolve_sqlite_database_target
from core.tasks.type_catalog import TaskTypeCatalog
from core.timing.constants import EXTENDED_TIMEOUT_SEC
from database.application_identity import read_database_application_id
from database.current_schema_validation import validate_current_database_schema
from database.repositories.users.initial_user_provisioning import sync_resolve_initial_user_outcome
from database.schema_version import CURRENT_DATABASE_SCHEMA_VERSION, read_database_schema_version


def inspect_initial_user_outcome(
    database_path: str,
    *,
    identity: FileIdentity,
    username: str,
    hashed_password: str,
    edition: str,
    task_catalog: TaskTypeCatalog,
) -> Literal["committed", "not_committed", "unresolved"]:
    observed = FileIdentity.from_stat(os.stat(database_path, follow_symlinks=False))
    if not identity.matches_file_object(observed):
        raise StateError(
            "Database identity changed after initialization; the account outcome is unresolved."
        )
    target, uri = resolve_sqlite_database_target(
        database_path,
        is_shared_memory_mode=False,
        read_only=False,
        require_existing=True,
    )
    deadline = deadline_after(EXTENDED_TIMEOUT_SEC)
    connection = connect_sqlite(target, timeout=EXTENDED_TIMEOUT_SEC, uri=uri)
    outcome: Literal["committed", "not_committed", "unresolved"]
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.set_progress_handler(lambda: int(deadline.expired()), 1000)
        version = read_database_schema_version(connection)
        application_id = read_database_application_id(connection)
        if (
            version != CURRENT_DATABASE_SCHEMA_VERSION
            or application_id != SOAI_DATABASE_APPLICATION_ID
        ):
            outcome = "unresolved"
        else:
            validate_current_database_schema(connection, task_catalog, repair_future_sessions=False)
            outcome = sync_resolve_initial_user_outcome(
                connection, username, hashed_password, edition
            )
    finally:
        connection.close()
    final_identity = FileIdentity.from_stat(os.stat(database_path, follow_symlinks=False))
    if not identity.matches_file_object(final_identity):
        return "unresolved"
    return outcome


__all__ = ("inspect_initial_user_outcome",)
