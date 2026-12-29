"""SoAI - Private backup database staging before restore maintenance [backend/app/backup/restore_database_staging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from app.backup.backup_timeout_settings import get_positive_float_config
from app.backup.restore_bindings import (
    require_active_database_destination,
    verify_restore_bindings,
)
from app.backup.restore_destinations import build_restore_destinations
from app.backup.restore_staging import (
    StagedRestorePaths,
    allocate_staging_paths,
    stage_restore_item,
    verify_staged_item,
)
from app.backup.sqlite_backup import remove_sqlite_backup_destination_files
from app.backup.validated_manifest_entries import build_validated_manifest_entries
from core.archives.reservations import open_write_claim
from core.backup.manifest import normalize_manifest_files_map
from core.backup.paths import get_backup_relative_database_path
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_exception
from core.errors.exceptions import ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from database.restore_database_validation import sync_prepare_staged_restore_database

if TYPE_CHECKING:
    from app.backup.internal_protocols import ConfigProviderProtocol, FilesProviderProtocol
    from app.backup.validated_manifest_entries import ValidatedManifestEntry
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol
    from core.logging.protocols import LoggerProtocol
    from core.tasks.type_catalog import TaskTypeCatalog
    from core.types.json import JSONDict

__all__ = (
    "PreparedRestoreTargets",
    "discard_staged_restore_database",
    "prepare_restore_targets",
)

OPERATION_DISCARD = "app.backup.restore_database_staging.discard"


@dataclass(frozen=True, slots=True)
class PreparedRestoreTargets:
    manifest_files: JSONDict
    restore_destinations: dict[str, str]
    staged_database: StagedRestorePaths | None


async def prepare_restore_targets(
    *,
    backup_path: str,
    manifest: JSONDict,
    active_database_path: str,
    base_path: str,
    config: ConfigProviderProtocol,
    files: FilesProviderProtocol,
    reservation: DiskSpaceReservationLeaseProtocol | None,
    required_bytes: int,
    task_catalog: TaskTypeCatalog,
    log: LoggerProtocol,
) -> PreparedRestoreTargets:
    raw_manifest_files = manifest.get("files")
    if not isinstance(raw_manifest_files, dict):
        raise ValidationError("Manifest files must be a dictionary.")
    manifest_files = normalize_manifest_files_map(raw_manifest_files)
    restore_destinations = build_restore_destinations(config, files)
    require_active_database_destination(restore_destinations, active_database_path)
    entries = build_validated_manifest_entries(manifest_files)
    await run_joined_thread_call(
        partial(
            verify_restore_bindings,
            backup_path=backup_path,
            entries=entries,
            restore_destinations=restore_destinations,
            base_path=base_path,
            logger=log,
        ),
        task_name="backup-restore-binding-verification",
    )
    database_entry = next(
        (entry for entry in entries if entry.rel_path == get_backup_relative_database_path()),
        None,
    )
    staged_database = (
        None
        if database_entry is None
        else await _stage_restore_database(
            backup_path=backup_path,
            entry=database_entry,
            database_path=restore_destinations["db_path"],
            copy_timeout_seconds=get_positive_float_config(
                config,
                "DATA.BACKUP.RESTORE_COPY_TIMEOUT_SECONDS",
                1800.0,
            ),
            reservation=reservation,
            required_bytes=required_bytes,
            task_catalog=task_catalog,
            log=log,
        )
    )
    return PreparedRestoreTargets(manifest_files, restore_destinations, staged_database)


async def _stage_restore_database(
    *,
    backup_path: str,
    entry: ValidatedManifestEntry,
    database_path: str,
    copy_timeout_seconds: float,
    reservation: DiskSpaceReservationLeaseProtocol | None,
    required_bytes: int,
    task_catalog: TaskTypeCatalog,
    log: LoggerProtocol,
) -> StagedRestorePaths:
    staged_paths = allocate_staging_paths(database_path, is_directory=False)
    staged = False
    try:
        with open_write_claim(reservation, size_bytes=required_bytes) as claim:
            restored_size, restored_hash = await stage_restore_item(
                source_path=os.path.join(backup_path, entry.rel_path),
                staged_paths=staged_paths,
                is_directory=False,
                deadline_monotonic=deadline_after(copy_timeout_seconds).deadline_monotonic,
            )
            verify_staged_item(
                restored_size=restored_size,
                restored_hash=restored_hash,
                expected_size=entry.size_bytes,
                expected_hash=entry.sha256_hash,
                rel_path=entry.rel_path,
            )
            await run_joined_thread_call(
                partial(
                    sync_prepare_staged_restore_database,
                    staged_paths.staging_path,
                    logger=log,
                    task_catalog=task_catalog,
                ),
                task_name="backup-restore-database-staging-validation",
                retain_resources_until_complete=True,
            )
            if claim is not None:
                claim.commit()
        staged = True
    finally:
        if not staged:
            await discard_staged_restore_database(staged_paths, log=log)
    return staged_paths


async def discard_staged_restore_database(
    staged_paths: StagedRestorePaths,
    *,
    log: LoggerProtocol,
) -> None:
    try:
        await run_joined_thread_call(
            remove_sqlite_backup_destination_files,
            staged_paths.staging_path,
            task_name="backup-restore-database-staging-discard",
            retain_resources_until_complete=True,
        )
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            log,
            exception,
            message="Failed to discard the staged restore database.",
            operation=OPERATION_DISCARD,
            details={"staging_path": staged_paths.staging_path},
            level="warning",
        )
