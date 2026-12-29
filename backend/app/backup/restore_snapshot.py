"""SoAI - Pre-restore snapshot creation and rollback operations [backend/app/backup/restore_snapshot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sqlite3
from functools import partial
from typing import TYPE_CHECKING

from app.backup.backup_removal import (
    remove_tree_no_symlinks,
    sync_remove_tree_no_symlinks,
)
from app.backup.copy_no_symlinks.file_copy import sync_copy_file_no_symlinks
from app.backup.copy_no_symlinks.tree_copy import (
    sync_copy_tree_no_symlinks,
    sync_fsync_directory_tree,
)
from app.backup.copy_no_symlinks.tree_hashing import sync_hash_directory_no_symlinks
from app.backup.restore_destinations import (
    ensure_restore_destination_is_safe,
    resolve_restore_destination,
)
from app.backup.restore_journal import (
    RestoreJournalItem,
    RestoreJournalState,
    create_restore_journal,
    get_restore_journal_path,
    transition_restore_journal,
)
from app.backup.restore_replaced_directories import (
    sync_discard_replaced_directory,
    sync_set_directory_aside,
)
from app.backup.restore_snapshot_provenance import (
    require_trusted_snapshot_database,
    write_snapshot_database_provenance,
)
from core.backup.manifest import normalize_manifest_rel_path
from core.backup.paths import get_backup_relative_database_path
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import StateError, ValidationError
from core.filesystem.async_queries import async_isdir, async_path_exists
from core.filesystem.atomic_write_primitives import fsync_directory
from core.logging.protocols import LoggerProtocol
from database.core.sqlite_restore_gate import (
    require_no_wal_sidecars,
    sync_open_sqlite_restore_gate,
    sync_transfer_sqlite_database,
    sync_write_sqlite_snapshot,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "cleanup_pre_restore_snapshot",
    "create_pre_restore_snapshot",
    "get_pre_restore_snapshot_path",
    "rollback_from_snapshot",
)


def get_pre_restore_snapshot_path(backups_path: str) -> str:
    return os.path.abspath(os.path.join(backups_path, ".pre_restore_snapshot"))


def _sync_fsync_snapshot(snapshot_path: str) -> None:
    sync_fsync_directory_tree(snapshot_path)
    fsync_directory(os.path.dirname(snapshot_path), strict=True)


def _sync_remove_path_durably(path: str) -> bool:
    existed = os.path.lexists(path)
    sync_remove_tree_no_symlinks(path)
    parent_path = os.path.dirname(path)
    if os.path.isdir(parent_path):
        fsync_directory(parent_path, strict=True)
    elif existed:
        raise StateError("Restore rollback destination parent disappeared during cleanup.")
    return existed


def _paths_overlap(first_path: str, second_path: str) -> bool:
    normalized_first = os.path.normcase(os.path.abspath(first_path))
    normalized_second = os.path.normcase(os.path.abspath(second_path))
    try:
        common_path = os.path.commonpath((normalized_first, normalized_second))
    except ValueError:
        return False
    return common_path in {normalized_first, normalized_second}


def _validate_transaction_paths(
    *,
    project_root: str,
    snapshot_path: str,
    snapshot_items: dict[str, RestoreJournalItem],
) -> None:
    transaction_paths = (snapshot_path, get_restore_journal_path(project_root))
    destinations = list(snapshot_items.values())
    for index, item in enumerate(destinations):
        for transaction_path in transaction_paths:
            if _paths_overlap(item.destination_path, transaction_path):
                raise StateError("Restore destination overlaps transaction recovery storage.")
        for other_item in destinations[index + 1 :]:
            if _paths_overlap(item.destination_path, other_item.destination_path):
                raise StateError("Restore destinations overlap each other.")


async def create_pre_restore_snapshot(
    *,
    project_root: str,
    backups_path: str,
    manifest_files: JSONDict,
    restore_destinations: dict[str, str],
    database_gate: sqlite3.Connection | None,
    log: LoggerProtocol,
) -> RestoreJournalState:
    snapshot_path = get_pre_restore_snapshot_path(backups_path)
    database_rel_path = get_backup_relative_database_path()
    snapshot_items: dict[str, RestoreJournalItem] = {}
    for rel_path in manifest_files:
        normalized_rel_path = normalize_manifest_rel_path(str(rel_path))
        destination_path = resolve_restore_destination(
            normalized_rel_path,
            restore_destinations=restore_destinations,
        )
        snapshot_items[normalized_rel_path] = RestoreJournalItem(
            destination_path=destination_path,
            existed=await async_path_exists(destination_path),
        )
    _validate_transaction_paths(
        project_root=project_root,
        snapshot_path=snapshot_path,
        snapshot_items=snapshot_items,
    )
    journal_state = await create_restore_journal(
        project_root,
        snapshot_path=snapshot_path,
        items=snapshot_items,
    )
    if await async_path_exists(snapshot_path):
        await remove_tree_no_symlinks(snapshot_path)
    await run_joined_thread_call(
        partial(os.makedirs, snapshot_path, mode=0o700, exist_ok=False),
        task_name="backup-restore-snapshot-root-create",
    )
    for rel_path, snapshot_item in snapshot_items.items():
        if not snapshot_item.existed:
            continue
        snapshot_item_path = os.path.join(snapshot_path, rel_path)
        ensure_restore_destination_is_safe(snapshot_item_path)
        await run_joined_thread_call(
            partial(
                os.makedirs,
                os.path.dirname(snapshot_item_path),
                mode=0o700,
                exist_ok=True,
            ),
            task_name="backup-restore-snapshot-parent-create",
        )
        if rel_path == database_rel_path:
            if database_gate is None:
                raise StateError("A database snapshot requires exclusive SQLite ownership.")
            await run_joined_thread_call(
                sync_write_sqlite_snapshot,
                database_gate,
                snapshot_item_path,
                task_name="backup-restore-snapshot-database",
                retain_resources_until_complete=True,
            )
            await run_joined_thread_call(
                write_snapshot_database_provenance,
                snapshot_path,
                rel_path,
                task_name="backup-restore-snapshot-database-provenance",
                retain_resources_until_complete=True,
            )
        elif await async_isdir(snapshot_item.destination_path):
            await run_joined_thread_call(
                sync_copy_tree_no_symlinks,
                snapshot_item.destination_path,
                snapshot_item_path,
                task_name="backup-restore-snapshot-directory-copy",
                retain_resources_until_complete=True,
            )
        else:
            await run_joined_thread_call(
                sync_copy_file_no_symlinks,
                snapshot_item.destination_path,
                snapshot_item_path,
                task_name="backup-restore-snapshot-file-copy",
                retain_resources_until_complete=True,
            )
    await run_joined_thread_call(
        _sync_fsync_snapshot,
        snapshot_path,
        task_name="backup-restore-snapshot-sync",
        retain_resources_until_complete=True,
    )
    prepared_state = await transition_restore_journal(
        project_root,
        expected_state=journal_state,
        phase="prepared",
    )
    log.info(
        "Created durable pre-restore snapshot with %d items at %s",
        len(snapshot_items),
        snapshot_path,
    )
    return prepared_state


def _sync_rollback_database(
    snapshot_path: str,
    rel_path: str,
    destination_path: str,
    database_gate: sqlite3.Connection | None,
) -> None:
    require_trusted_snapshot_database(snapshot_path, rel_path)
    snapshot_item_path = os.path.join(snapshot_path, rel_path)
    if database_gate is not None:
        sync_transfer_sqlite_database(snapshot_item_path, database_gate)
        return
    require_no_wal_sidecars(destination_path)
    recovery_gate = sync_open_sqlite_restore_gate(destination_path)
    try:
        sync_transfer_sqlite_database(snapshot_item_path, recovery_gate)
    finally:
        recovery_gate.close()


def _sync_directory_matches_snapshot(snapshot_item_path: str, destination_path: str) -> bool:
    try:
        return sync_hash_directory_no_symlinks(destination_path) == sync_hash_directory_no_symlinks(
            snapshot_item_path
        )
    except (OSError, StateError, ValidationError):
        return False


def _sync_rollback_directory(snapshot_item_path: str, destination_path: str) -> bool:
    if os.path.isdir(destination_path):
        if _sync_directory_matches_snapshot(snapshot_item_path, destination_path):
            return False
        sync_discard_replaced_directory(sync_set_directory_aside(destination_path))
    else:
        sync_remove_tree_no_symlinks(destination_path)
    sync_copy_tree_no_symlinks(snapshot_item_path, destination_path)
    sync_fsync_directory_tree(destination_path)
    return True


def _sync_rollback_file(snapshot_item_path: str, destination_path: str) -> None:
    sync_remove_tree_no_symlinks(destination_path)
    sync_copy_file_no_symlinks(snapshot_item_path, destination_path)


async def rollback_from_snapshot(
    *,
    state: RestoreJournalState,
    database_gate: sqlite3.Connection | None,
    log: LoggerProtocol,
) -> int:
    snapshot_path = state.snapshot_path
    if not await async_path_exists(snapshot_path):
        raise StateError("Pre-restore snapshot is unavailable for rollback.")
    rollback_count = 0
    for rel_path, snapshot_item in state.items.items():
        destination_path = snapshot_item.destination_path
        ensure_restore_destination_is_safe(destination_path)
        destination_parent = os.path.dirname(destination_path)
        if not snapshot_item.existed:
            removed = await run_joined_thread_call(
                _sync_remove_path_durably,
                destination_path,
                task_name="backup-restore-rollback-new-item-remove",
                retain_resources_until_complete=True,
            )
            if removed:
                rollback_count += 1
            continue
        snapshot_item_path = os.path.join(snapshot_path, rel_path)
        ensure_restore_destination_is_safe(snapshot_item_path)
        if not await async_path_exists(snapshot_item_path):
            raise StateError(
                f"Pre-restore snapshot is missing item for {rel_path}.",
                details={
                    "rel_path": rel_path,
                    "destination_path": destination_path,
                },
            )
        if rel_path == get_backup_relative_database_path():
            await run_joined_thread_call(
                _sync_rollback_database,
                snapshot_path,
                rel_path,
                destination_path,
                database_gate,
                task_name="backup-restore-rollback-database",
                retain_resources_until_complete=True,
            )
            rollback_count += 1
            continue
        await run_joined_thread_call(
            partial(os.makedirs, destination_parent, mode=0o700, exist_ok=True),
            task_name="backup-restore-rollback-parent-create",
        )
        if await async_isdir(snapshot_item_path):
            replaced = await run_joined_thread_call(
                _sync_rollback_directory,
                snapshot_item_path,
                destination_path,
                task_name="backup-restore-rollback-directory",
                retain_resources_until_complete=True,
            )
            if not replaced:
                continue
        else:
            await run_joined_thread_call(
                _sync_rollback_file,
                snapshot_item_path,
                destination_path,
                task_name="backup-restore-rollback-file",
                retain_resources_until_complete=True,
            )
        await run_joined_thread_call(
            partial(fsync_directory, destination_parent, strict=True),
            task_name="backup-restore-rollback-parent-sync",
        )
        rollback_count += 1
    log.info("Rolled back %d items from pre-restore snapshot.", rollback_count)
    return rollback_count


async def cleanup_pre_restore_snapshot(
    *,
    snapshot_path: str,
    log: LoggerProtocol,
) -> None:
    removed = await run_joined_thread_call(
        _sync_remove_path_durably,
        snapshot_path,
        task_name="backup-restore-snapshot-cleanup",
    )
    if removed:
        log.info("Cleaned up pre-restore snapshot.")
