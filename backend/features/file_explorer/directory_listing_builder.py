"""SoAI - Directory listing snapshot task execution [backend/features/file_explorer/directory_listing_builder.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import sqlite3
from functools import partial

from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.cancellation_cleanup import (
    uncancel_and_wait,
    wait_for_task_completion,
)
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import SoAIError
from core.errors.public_projection import project_public_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.directory_listing_models import DirectoryListingAuthorityDomain
from core.files.operations import async_remove_if_exists
from core.files.temp_files import create_secure_temp_file_descriptor
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.logging.trace import get_logger
from core.tasks.enums import TaskStatus
from core.tasks.finalization import finalize
from core.tasks.status_transitions import update_progress
from features.file_explorer.directory_listing_dependencies import (
    DirectoryListingBuilderDependencies,
)
from features.file_explorer.directory_listing_snapshot import (
    build_directory_listing_snapshot,
)
from features.file_explorer.directory_listing_state import DirectoryListingRecord
from features.file_explorer.runtime_settings import (
    resolve_file_explorer_runtime_settings,
)
from features.file_explorer.workspace_scope import FileSystemRootScope

__all__ = ("DirectoryListingBuilder",)

LOGGER_NAME = "SoAI.features.file_explorer.directory_listing_builder"
OPERATION_BUILD_DIRECTORY_LISTING = "file_explorer.directory_listing.build"
DIRECTORY_LISTING_HANDLED_EXCEPTIONS = HANDLED_RUNTIME_EXCEPTIONS + (sqlite3.Error,)


class DirectoryListingBuilder:
    __slots__ = (
        "_pool",
        "_config",
        "_files",
        "_mutation_locks",
        "_protected_paths",
        "_registry",
        "_task_registry",
        "_temp_directory",
    )

    def __init__(self, deps: DirectoryListingBuilderDependencies) -> None:
        self._pool = deps.pool
        self._config = deps.config
        self._files = deps.files
        self._mutation_locks = deps.mutation_locks
        self._protected_paths = deps.protected_paths
        self._registry = deps.registry
        self._task_registry = deps.task_registry
        self._temp_directory = ""

    def initialize(self) -> None:
        self._temp_directory = resolve_file_explorer_runtime_settings(
            self._config,
            self._files,
        ).temp_dir

    async def build_listing_task(
        self,
        *,
        listing_id: str,
        user_id: int,
        authority_domain: DirectoryListingAuthorityDomain,
        task_id: str,
    ) -> None:
        record = await self._registry.get(
            listing_id,
            user_id=user_id,
            authority_domain=authority_domain,
        )
        if record is None:
            await self._finalize_cancelled(task_id, "Directory listing was released.")
            return
        snapshot_path: str | None = None
        try:
            root_scope = FileSystemRootScope(
                root_path=record.root_path,
                allow_symlinks=record.allow_symlinks,
                protected_paths=self._protected_paths,
            )
            real_path = await run_joined_thread_call(
                root_scope.resolve,
                record.virtual_path,
                pool=self._pool,
                task_name="file-explorer-resolve",
            )
            file_descriptor, snapshot_path = create_secure_temp_file_descriptor(
                directory=self._temp_directory,
                prefix="soai-file-listing-",
                suffix=".sqlite3",
            )
            os.close(file_descriptor)
            await update_progress(
                self._task_registry,
                task_id,
                0,
                status_message="Indexing directory...",
            )
            total = await self._run_snapshot_worker(
                record=record,
                real_path=real_path,
                snapshot_path=snapshot_path,
            )
            async with record.io_lock:
                if record.cancellation_event.is_set():
                    raise TaskCancelledError(
                        "file_explorer_listing",
                        "Directory listing was cancelled.",
                    )
                if not await self._registry.mark_ready(
                    listing_id,
                    snapshot_path=snapshot_path,
                ):
                    await self._remove_snapshot(snapshot_path)
                    await self._finalize_cancelled(
                        task_id,
                        "Directory listing was released.",
                    )
                    return
                await finalize(
                    self._task_registry,
                    task_id,
                    TaskStatus.COMPLETED,
                    result={"listing_id": listing_id, "total": total},
                    status_message="Directory indexed.",
                )
        except asyncio.CancelledError:
            record.cancellation_event.set()
            await uncancel_and_wait(
                self._cancel_listing(
                    listing_id=listing_id,
                    task_id=task_id,
                    snapshot_path=snapshot_path,
                ),
            )
        except TaskCancelledError:
            record.cancellation_event.set()
            await self._cancel_listing(
                listing_id=listing_id,
                task_id=task_id,
                snapshot_path=snapshot_path,
            )
        except DIRECTORY_LISTING_HANDLED_EXCEPTIONS as exception:
            failure = (
                build_filesystem_operation_error(exception)
                if isinstance(exception, OSError)
                else coerce_to_soai_error(exception, operation=OPERATION_BUILD_DIRECTORY_LISTING)
            )
            log_exception(
                get_logger(LOGGER_NAME),
                failure,
                message="Directory listing snapshot failed.",
                operation=OPERATION_BUILD_DIRECTORY_LISTING,
                level="warning" if 400 <= failure.http_status < 500 else "error",
                details={"listing_id": listing_id, "task_id": task_id},
            )
            await self._handle_failure(
                listing_id=listing_id,
                task_id=task_id,
                snapshot_path=snapshot_path,
                failure=failure,
            )

    async def _run_snapshot_worker(
        self,
        *,
        record: DirectoryListingRecord,
        real_path: str,
        snapshot_path: str,
    ) -> int:
        if record.authority_domain == "admin_host":
            return await self._scan_snapshot(record, real_path, snapshot_path)
        async with self._mutation_locks.lock(real_path):
            return await self._scan_snapshot(record, real_path, snapshot_path)

    async def _scan_snapshot(
        self,
        record: DirectoryListingRecord,
        real_path: str,
        snapshot_path: str,
    ) -> int:
        worker = create_ephemeral_task(
            run_joined_thread_call(
                partial(
                    build_directory_listing_snapshot,
                    snapshot_path=snapshot_path,
                    real_path=real_path,
                    cancellation_event=record.cancellation_event,
                    allow_symlinks=record.allow_symlinks,
                    protected_paths=self._protected_paths,
                ),
                pool=self._pool,
                task_name="file-explorer-snapshot",
            ),
            name=f"file-explorer-listing-{record.listing_id}",
            log_exceptions=False,
        )
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError as cancellation_exception:
            record.cancellation_event.set()
            await wait_for_task_completion(worker)
            if not worker.cancelled():
                worker_exception = worker.exception()
                if worker_exception is not None:
                    raise worker_exception from cancellation_exception
            raise

    async def _handle_failure(
        self,
        *,
        listing_id: str,
        task_id: str,
        snapshot_path: str | None,
        failure: SoAIError,
    ) -> None:
        await self._remove_snapshot(snapshot_path)
        await self._registry.mark_failed(listing_id)
        public_error = project_public_exception(failure, trace_id=task_id)
        await finalize(
            self._task_registry,
            task_id,
            TaskStatus.FAILED,
            error_code=failure.http_status,
            error_type=str(public_error.code),
            error_message=public_error.message,
            status_message="Directory indexing failed.",
            public_error=public_error,
        )

    async def _cancel_listing(
        self,
        *,
        listing_id: str,
        task_id: str,
        snapshot_path: str | None,
    ) -> None:
        await self._remove_snapshot(snapshot_path)
        await self._registry.mark_failed(listing_id)
        await self._finalize_cancelled(task_id, "Cancelled.")

    @staticmethod
    async def _remove_snapshot(snapshot_path: str | None) -> None:
        if snapshot_path is None:
            return
        await async_remove_if_exists(snapshot_path, logger=get_logger(LOGGER_NAME))

    async def _finalize_cancelled(self, task_id: str, message: str) -> None:
        await finalize(
            self._task_registry,
            task_id,
            TaskStatus.CANCELLED,
            error_message=message,
            status_message=message,
        )
