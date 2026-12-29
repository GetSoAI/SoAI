"""SoAI - Durable committed restore task finalization [backend/app/backup/restore_committed_finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sqlite3
from collections.abc import Mapping
from functools import partial
from typing import TYPE_CHECKING

from app.backup.restore_journal import RestoreCompletionRecord, RestoreJournalItem
from core.backup.paths import get_backup_relative_database_path
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import StateError
from core.sqlite.file_permissions import secure_sqlite_file_permissions
from core.tasks.enums import TaskStatus
from core.tasks.finalization import finalize
from core.tasks.type_catalog import TASK_TYPE_BACKUP_RESTORE, TaskTypeCatalog
from database.core.sqlite_restore_gate import (
    require_no_wal_sidecars,
    sync_open_sqlite_restore_gate,
)
from database.repositories.tasks.backup import (
    sync_finalize_restored_backup_task,
    sync_finalize_restored_backup_task_on_connection,
)
from database.restore_database_validation import sync_validate_installed_database

if TYPE_CHECKING:
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task

__all__ = (
    "accept_restored_database",
    "finalize_committed_restore_record",
    "restore_replaces_database",
)


def _validate_registry_task_identity(
    task: Task,
    record: RestoreCompletionRecord,
) -> None:
    if (
        task.task_type != TASK_TYPE_BACKUP_RESTORE
        or task.user_id != record.user_id
        or task.owner_id != record.backup_id
        or task.owner_type != "system"
        or task.cancellation_id != record.cancellation_id
    ):
        raise StateError("Committed restore task identity changed during finalization.")


def _validate_finalized_registry_task(
    task: Task,
    record: RestoreCompletionRecord,
) -> None:
    _validate_registry_task_identity(task, record)
    if task.status != TaskStatus.COMPLETED or dict(task.result or {}) != record.result:
        raise StateError("Committed restore task has a conflicting terminal result.")


def restore_replaces_database(
    record: RestoreCompletionRecord,
    journal_items: Mapping[str, RestoreJournalItem],
) -> bool:
    database_item = journal_items.get(get_backup_relative_database_path())
    if database_item is None:
        return False
    if os.path.normcase(database_item.destination_path) != os.path.normcase(record.database_path):
        raise StateError("Committed restore database entry differs from its recorded destination.")
    return True


def _sync_accept_on_gate(
    gate: sqlite3.Connection,
    record: RestoreCompletionRecord,
    *,
    task_catalog: TaskTypeCatalog,
    database_replaced: bool,
) -> None:
    if database_replaced:
        sync_validate_installed_database(gate, task_catalog)
    sync_finalize_restored_backup_task_on_connection(
        gate,
        task_id=record.task_id,
        user_id=record.user_id,
        backup_id=record.backup_id,
        cancellation_id=record.cancellation_id,
        completed_at_ms=record.completed_at_ms,
        result=record.result,
        success=True,
        interrupt_image_tasks=database_replaced,
    )


def _sync_accept_restored_database(
    record: RestoreCompletionRecord,
    *,
    task_catalog: TaskTypeCatalog,
    database_replaced: bool,
    database_gate: sqlite3.Connection | None,
) -> None:
    if database_gate is not None:
        _sync_accept_on_gate(
            database_gate,
            record,
            task_catalog=task_catalog,
            database_replaced=database_replaced,
        )
        return
    if not database_replaced and not record.database_was_shutdown:
        sync_finalize_restored_backup_task(
            db_path=record.database_path,
            task_id=record.task_id,
            user_id=record.user_id,
            backup_id=record.backup_id,
            cancellation_id=record.cancellation_id,
            completed_at_ms=record.completed_at_ms,
            result=record.result,
            success=True,
        )
        return
    if database_replaced:
        require_no_wal_sidecars(record.database_path)
    recovery_gate = sync_open_sqlite_restore_gate(record.database_path)
    try:
        _sync_accept_on_gate(
            recovery_gate,
            record,
            task_catalog=task_catalog,
            database_replaced=database_replaced,
        )
    finally:
        recovery_gate.close()


async def accept_restored_database(
    record: RestoreCompletionRecord,
    *,
    journal_items: Mapping[str, RestoreJournalItem],
    task_catalog: TaskTypeCatalog,
    database_gate: sqlite3.Connection | None,
) -> None:
    await run_joined_thread_call(
        partial(
            _sync_accept_restored_database,
            record,
            task_catalog=task_catalog,
            database_replaced=restore_replaces_database(record, journal_items),
            database_gate=database_gate,
        ),
        task_name="backup-restore-database-acceptance",
        retain_resources_until_complete=True,
    )
    await run_joined_thread_call(
        secure_sqlite_file_permissions,
        record.database_path,
        task_name="backup-restore-completion-database-permissions",
    )


async def finalize_committed_restore_record(
    record: RestoreCompletionRecord,
    *,
    registry: TaskRegistryProtocol,
) -> bool:
    existing = await registry.get(record.task_id)
    if existing is None:
        return False
    _validate_registry_task_identity(existing, record)
    task = await finalize(
        registry,
        record.task_id,
        TaskStatus.COMPLETED,
        prefetched_task=existing,
        result=record.result,
    )
    if task is None:
        raise StateError("Committed restore task disappeared during finalization.")
    _validate_finalized_registry_task(task, record)
    return True
