"""SoAI - File explorer hash task worker [backend/features/file_explorer/task_worker/hash_worker.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import NotFoundError, SecurityError, ValidationError
from core.errors.public_projection import project_public_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.content_errors import FileContentChangedError
from core.files.managed_storage_errors import FileInUseError
from core.logging.trace import get_logger
from core.tasks.enums import TaskStatus
from core.tasks.finalization import finalize
from core.tasks.status_transitions import update_progress
from features.file_explorer.dependencies import FileExplorerHashWorkerDependencies
from features.file_explorer.path_resolution import canonicalize_virtual_path

__all__ = ("FileExplorerHashWorker",)

LOGGER_NAME = "SoAI.features.file_explorer.hash_worker"
OPERATION_FILE_EXPLORER_COMPUTE_HASH = "file_explorer.compute_hash"
HASH_TASK_FAILURES: tuple[type[Exception], ...] = (
    *RECOVERABLE_EXCEPTIONS,
    FileContentChangedError,
    FileInUseError,
    NotFoundError,
    SecurityError,
    ValidationError,
    OSError,
)


class FileExplorerHashWorker:
    __slots__ = ("_pool", "_core", "_task_registry")

    def __init__(self, deps: FileExplorerHashWorkerDependencies) -> None:
        self._pool = deps.pool
        self._task_registry = deps.task_registry
        self._core = deps.core

    async def compute_hash_async(
        self,
        user_id: int,
        workspace_path_resolved: str,
        virtual_path: str,
        *,
        task_id: str,
    ) -> None:
        logger = get_logger(LOGGER_NAME)
        _ = user_id
        try:
            root_scope = self._core.create_workspace_scope(workspace_path_resolved)
            virtual_path = canonicalize_virtual_path(root_scope, virtual_path)
            real_path = await run_joined_thread_call(
                root_scope.resolve,
                virtual_path,
                pool=self._pool,
                task_name="file-explorer-resolve",
                retain_resources_until_complete=True,
            )
            if not await asyncio.to_thread(os.path.isfile, real_path):
                await finalize(
                    self._task_registry,
                    task_id,
                    TaskStatus.FAILED,
                    error_message=f"File not found: {virtual_path}",
                )
                return

            await update_progress(
                self._task_registry,
                task_id,
                0,
                status_message="Computing SHA256 hash...",
            )
            sha256 = await self._core.hash_workspace_file(root_scope, real_path)

            await finalize(
                self._task_registry,
                task_id,
                TaskStatus.COMPLETED,
                result={"sha256": sha256},
                status_message="Hash computed successfully",
            )
        except asyncio.CancelledError:
            await finalize(
                self._task_registry,
                task_id,
                TaskStatus.CANCELLED,
                error_message="Cancelled.",
                status_message="Cancelled.",
            )
            return
        except HASH_TASK_FAILURES as exception:
            error = coerce_to_soai_error(exception, operation=OPERATION_FILE_EXPLORER_COMPUTE_HASH)
            if isinstance(exception, RECOVERABLE_EXCEPTIONS):
                log_exception(
                    logger,
                    error,
                    message="Task compute_hash failed",
                    operation=OPERATION_FILE_EXPLORER_COMPUTE_HASH,
                )
            public_error = project_public_exception(error, trace_id=task_id)
            await finalize(
                self._task_registry,
                task_id,
                TaskStatus.FAILED,
                error_code=error.http_status,
                error_type=str(public_error.code),
                error_message=public_error.message,
                status_message=public_error.message,
                public_error=public_error,
            )
