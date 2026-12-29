"""SoAI - Backup restoration task orchestration [backend/app/backup/restore_task_runner.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import AsyncExitStack
from functools import partial
from typing import TYPE_CHECKING

from app.backup.backup_locking import release_operations_lock
from app.backup.internal_protocols import RestoreTaskRunnerContext
from app.backup.licensing_recovery import validate_restore_licensing_pair
from app.backup.restore_bindings import require_active_database_destination
from app.backup.restore_claimed_execution import (
    execute_claimed_restore_writes,
)
from app.backup.restore_committed_finalization import accept_restored_database
from app.backup.restore_completion import (
    aggregate_restore_results,
    complete_committed_restore,
)
from app.backup.restore_database_staging import (
    discard_staged_restore_database,
    prepare_restore_targets,
)
from app.backup.restore_destinations import build_restore_destinations
from app.backup.restore_disk_reservations import reserve_restore_disk_space
from app.backup.restore_journal import (
    RestoreCompletionRecord,
    transition_restore_journal,
)
from app.backup.restore_maintenance import enter_maintenance_mode
from app.backup.restore_phase_rollback import handle_cancelled_phase_rollback
from app.backup.restore_phases import acquire_restore_database_ownership
from app.backup.restore_staging_cleanup import cleanup_stale_restore_staging_artifacts
from app.backup.restore_task_failures import handle_restore_task_exception
from app.backup.restore_validation import validate_and_prepare_restore
from core.backup.paths import (
    get_backup_relative_config_path,
    get_backup_relative_database_path,
    get_backup_relative_encryption_key_path,
    get_backup_relative_files_path,
)
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_exception
from core.errors.exceptions import (
    InsufficientDiskSpaceError,
    NotFoundError,
    SecurityError,
    StateError,
    ValidationError,
)
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.timing.epoch import epoch_ms

if TYPE_CHECKING:
    from app.backup.restore_staging import StagedRestorePaths
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol
    from core.types.json import JSONDict

__all__ = ("run_restore_backup_task",)

LOGGER_NAME = "SoAI.app.backup.restore_task_runner"
OPERATION = "app.backup.restore_task_runner.run_restore_backup_task"
_TYPED_RESTORE_FAILURES: tuple[type[Exception], ...] = (
    NotFoundError,
    ValidationError,
    SecurityError,
    StateError,
    InsufficientDiskSpaceError,
)


def _consume_current_task_cancellation() -> None:
    current_task = asyncio.current_task()
    if current_task is None:
        return
    for _ in range(current_task.cancelling()):
        current_task.uncancel()


async def _request_committed_restore_recovery(
    context: RestoreTaskRunnerContext,
) -> None:
    context.runtime_dependencies.request_restart(
        "backup_restore_commit_recovery_pending",
    )


async def run_restore_backup_task(
    self: RestoreTaskRunnerContext,
    task_id: str,
    backup_id: str,
    *,
    user_id: int,
    cancellation_id: str,
) -> None:
    logger = get_logger(LOGGER_NAME)
    registry = self.runtime_dependencies.task_registry
    restore_destinations: dict[str, str] | None = None
    backups_path = self.backups_path
    assets = AsyncExitStack()
    operations_lock = None
    project_root = ""
    database_core_shutdown = False
    maintenance_transition_started = False
    snapshot_reservation: DiskSpaceReservationLeaseProtocol | None = None
    restore_reservation: DiskSpaceReservationLeaseProtocol | None = None
    restore_results: list[JSONDict] = []
    durable_commit_completed = False
    staged_database: StagedRestorePaths | None = None
    database_gate: sqlite3.Connection | None = None

    try:
        validated_context = await validate_and_prepare_restore(
            backup_id=backup_id,
            backups_path=backups_path,
            config=self.config,
            files=self.files,
            log=logger,
        )
        operations_lock = validated_context.operations_lock
        manifest = validated_context.manifest
        backup_id = validated_context.backup_id
        backup_path = validated_context.backup_path
        snapshot_reservation, restore_reservation = reserve_restore_disk_space(
            storage_manager=self.runtime_dependencies.storage_manager,
            backups_path=backups_path,
            backup_id=backup_id,
            backup_path=backup_path,
            snapshot_required_bytes=validated_context.snapshot_required_bytes,
            write_required_bytes_by_path=validated_context.write_required_bytes_by_path,
        )
        raw_project_root = self.config.get("SYSTEM.PATHS.BASE")
        if not isinstance(raw_project_root, str) or not raw_project_root.strip():
            raise StateError(
                "Application base path is unavailable for licensing restore validation."
            )
        project_root = raw_project_root
        active_database_path = self.runtime_dependencies.database_core.writer.db_path
        prepared_targets = await prepare_restore_targets(
            backup_path=backup_path,
            manifest=manifest,
            active_database_path=active_database_path,
            base_path=project_root,
            config=self.config,
            files=self.files,
            reservation=restore_reservation,
            required_bytes=validated_context.database_required_bytes,
            task_catalog=registry.task_catalog,
            log=logger,
        )
        manifest_files = prepared_targets.manifest_files
        restore_destinations = prepared_targets.restore_destinations
        staged_database = prepared_targets.staged_database

        async with self.restore_lock:
            maintenance_transition_started = True
            await enter_maintenance_mode(
                runtime_dependencies=self.runtime_dependencies,
                registry=registry,
                runtime_quiescence=self.restore_runtime_quiescence,
                task_id=task_id,
                cancellation_id=cancellation_id,
            )

            if build_restore_destinations(self.config, self.files) != restore_destinations:
                raise StateError("Restore destinations changed while maintenance mode began.")
            require_active_database_destination(restore_destinations, active_database_path)
            await cleanup_stale_restore_staging_artifacts(
                backups_path=backups_path,
                restore_destinations=restore_destinations,
                log=logger,
            )
            database_core_shutdown = any(
                relative_path in manifest_files
                for relative_path in (
                    get_backup_relative_database_path(),
                    get_backup_relative_encryption_key_path(),
                    get_backup_relative_files_path(),
                    get_backup_relative_config_path(),
                )
            )
            if database_core_shutdown:
                async with asyncio.timeout(LOCAL_IO_TIMEOUT_SEC):
                    await assets.enter_async_context(self.runtime_dependencies.image_assets_lease())
                database_gate = await acquire_restore_database_ownership(
                    runtime_dependencies=self.runtime_dependencies,
                    database_path=restore_destinations["db_path"],
                )
            await run_joined_thread_call(
                partial(
                    validate_restore_licensing_pair,
                    backup_path,
                    manifest,
                    manifest_files,
                    project_root,
                    expected_edition=self.edition,
                    live_database_connection=database_gate,
                ),
                task_name="backup-restore-licensing-pair-validation",
                retain_resources_until_complete=True,
            )

            claimed_result = await execute_claimed_restore_writes(
                context=self,
                project_root=project_root,
                backups_path=backups_path,
                backup_path=backup_path,
                backup_id=backup_id,
                task_id=task_id,
                user_id=user_id,
                manifest=manifest,
                manifest_files=manifest_files,
                restore_destinations=restore_destinations,
                restore_results=restore_results,
                registry=registry,
                logger=logger,
                snapshot_reservation=snapshot_reservation,
                restore_reservation=restore_reservation,
                snapshot_required_bytes=validated_context.snapshot_required_bytes,
                restore_required_bytes=validated_context.restore_required_bytes,
                database_core_shutdown=database_core_shutdown,
                staged_database=staged_database,
                database_gate=database_gate,
            )
            journal_state = claimed_result.journal_state
            if not claimed_result.restore_completed:
                return
            summary = aggregate_restore_results(restore_results, backup_id)
            if not summary.success:
                raise StateError("Restore writes cannot commit with recorded errors.")
            completion = RestoreCompletionRecord(
                task_id=task_id,
                user_id=user_id,
                backup_id=backup_id,
                cancellation_id=cancellation_id,
                database_path=restore_destinations["db_path"],
                database_was_shutdown=database_core_shutdown,
                completed_at_ms=epoch_ms(),
                result=summary.combined_result,
            )
            if database_core_shutdown:
                await accept_restored_database(
                    completion,
                    journal_items=journal_state.items,
                    task_catalog=registry.task_catalog,
                    database_gate=database_gate,
                )

            journal_state = await uncancel_then_cleanup(
                transition_restore_journal(
                    project_root,
                    expected_state=journal_state,
                    phase="committed",
                    completion=completion,
                )
            )
            _consume_current_task_cancellation()
            durable_commit_completed = True
            await uncancel_then_cleanup(
                complete_committed_restore(
                    project_root=project_root,
                    journal_state=journal_state,
                    restore_destinations=restore_destinations,
                    runtime_dependencies=self.runtime_dependencies,
                    registry=registry,
                    task_catalog=registry.task_catalog,
                    log=logger,
                )
            )
            _consume_current_task_cancellation()
    except asyncio.CancelledError:
        if durable_commit_completed:
            await uncancel_then_cleanup(_request_committed_restore_recovery(self))
        elif maintenance_transition_started and project_root:
            await uncancel_then_cleanup(
                handle_cancelled_phase_rollback(
                    context=self,
                    project_root=project_root,
                    database_gate=database_gate,
                )
            )
        raise
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        typed_failure = isinstance(exception, _TYPED_RESTORE_FAILURES)
        if durable_commit_completed or maintenance_transition_started or not typed_failure:
            log_exception(
                logger,
                exception,
                message=(
                    "Committed restore finalization will resume during startup."
                    if durable_commit_completed and typed_failure
                    else "Restore task runner failed."
                ),
                operation=OPERATION,
                details={"backup_id": backup_id, "task_id": task_id},
                level="warning",
            )
        if durable_commit_completed:
            await _request_committed_restore_recovery(self)
            return
        await handle_restore_task_exception(
            context=self,
            task_id=task_id,
            backup_id=backup_id,
            user_id=user_id,
            registry=registry,
            project_root=project_root,
            maintenance_transition_started=maintenance_transition_started,
            restore_destinations=restore_destinations,
            restore_results=restore_results,
            database_core_shutdown=database_core_shutdown,
            database_gate=database_gate,
            exception=exception,
        )
    finally:
        try:
            await assets.aclose()
        finally:
            if database_gate is not None:
                await uncancel_then_cleanup(
                    run_joined_thread_call(
                        database_gate.close,
                        task_name="backup-restore-database-ownership-release",
                        retain_resources_until_complete=True,
                    )
                )
            if staged_database is not None:
                await uncancel_then_cleanup(
                    discard_staged_restore_database(staged_database, log=logger)
                )
            if restore_reservation is not None:
                restore_reservation.release()
            if snapshot_reservation is not None:
                snapshot_reservation.release()
            if operations_lock is not None:
                await uncancel_then_cleanup(release_operations_lock(operations_lock, log=logger))
            if durable_commit_completed:
                _consume_current_task_cancellation()
