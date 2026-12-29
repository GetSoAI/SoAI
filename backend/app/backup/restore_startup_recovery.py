"""SoAI - Interrupted backup restore startup recovery [backend/app/backup/restore_startup_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from app.backup.backup_locking import acquire_operations_lock, release_operations_lock
from app.backup.restore_committed_finalization import accept_restored_database
from app.backup.restore_journal import (
    load_restore_journal,
    remove_restore_journal,
    transition_restore_journal,
)
from app.backup.restore_snapshot import cleanup_pre_restore_snapshot, rollback_from_snapshot
from core.errors.exceptions import StateError
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.logging.protocols import LoggerProtocol
from core.tasks.type_catalog import TaskTypeCatalog

__all__ = ("recover_interrupted_restore",)


async def recover_interrupted_restore(
    *,
    project_root: str,
    task_catalog: TaskTypeCatalog,
    log: LoggerProtocol,
) -> None:
    state = await load_restore_journal(project_root)
    if state is None:
        return
    backups_path = os.path.dirname(state.snapshot_path)
    operations_lock = await acquire_operations_lock(backups_path, timeout_seconds=0)
    try:
        current_state = await load_restore_journal(project_root)
        if current_state is None:
            return
        state = current_state
        if state.phase == "committed":
            completion = state.completion
            if completion is None:
                raise StateError("Committed restore journal has no completion record.")
            log.warning("Finalizing a committed backup restore before application startup.")
            await accept_restored_database(
                completion,
                journal_items=state.items,
                task_catalog=task_catalog,
                database_gate=None,
            )
        elif state.phase == "committing":
            log.warning("Recovering an interrupted backup restore before application startup.")
            try:
                await rollback_from_snapshot(state=state, database_gate=None, log=log)
            except OSError as exception:
                cause = build_filesystem_operation_error(exception).message
                raise StateError(
                    f"An interrupted restore could not be undone. {cause} Then start SoAI again. The data from before the restore is kept."
                ) from exception
            state = await transition_restore_journal(
                project_root,
                expected_state=state,
                phase="rolled_back",
            )
        await remove_restore_journal(project_root, expected_state=state)
        await cleanup_pre_restore_snapshot(snapshot_path=state.snapshot_path, log=log)
        log.info("Completed interrupted backup restore recovery.")
    finally:
        await release_operations_lock(operations_lock, log=log)
