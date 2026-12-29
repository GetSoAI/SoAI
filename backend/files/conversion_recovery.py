"""SoAI - Reconcile accepted file conversions before the agent startup sweep [backend/files/conversion_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import ApiError, StateError
from core.errors.public_projection import project_public_exception
from core.errors.unexpected_exceptions import TERMINAL_RUNTIME_EXCEPTIONS
from core.files.commit_preconditions import FilePublicationRecovery
from core.files.commit_receipt import FileCleanupIncompleteError, FilePublicationUncertainError
from core.files.content_verification import require_catalog_file_content
from core.files.conversion_lifecycle import (
    CONVERSION_PUBLICATION_STARTED,
    CONVERSION_RECOVERY_CODES,
    CONVERSION_STAGING_RETIRABLE,
    CONVERSION_STAGING_RETIRED,
)
from core.files.conversion_publication import ConversionPublication
from core.logging.trace import get_logger
from core.tasks.enums import TaskStatus
from core.tasks.type_catalog import (
    TASK_OWNER_FILE_EXPLORER_CONVERT,
    TASK_TYPE_FILE_EXPLORER_OP,
)
from core.validation.record_fields import require_non_empty_str
from files.conversion_output import retire_conversion_job
from files.conversion_registration import registration_result
from files.conversion_task import (
    accepted_conversion_storage_call,
    settle_conversion_task,
)
from files.conversion_tool_recovery import reconcile_conversion_tools

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.commit_preconditions import FileCommitPreconditions
    from core.files.commit_receipt import FileCommitReceipt
    from core.files.protocols_database import DatabaseFilesProtocol
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.protocols_query import TaskRegistryQueryView
    from core.tasks.task import Task
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from core.types.json import JSONDict

    type VerifyPublication = Callable[
        [str, str, FileCommitPreconditions, CancellationTokenProtocol], FileCommitReceipt | None
    ]

__all__ = ("ConversionStartupRecovery",)

LOGGER_NAME = "SoAI.files.conversion_recovery"
OPERATION = "files.convert.reconcile"
_OWNER = TASK_OWNER_FILE_EXPLORER_CONVERT
_PAGE_SIZE = 100


@dataclass(frozen=True, slots=True)
class ConversionStartupRecovery:
    scratch: str
    registry: TaskRegistryProtocol
    queries: TaskRegistryQueryView
    tools: DatabaseToolCallsProtocol
    verify: VerifyPublication
    database_files: DatabaseFilesProtocol
    storage_root: str

    async def reconcile(self) -> None:
        after_time = 0
        after_id = ""
        while True:
            tasks = await self.queries.query_active_by_type_keyset(
                TASK_TYPE_FILE_EXPLORER_OP,
                after_created_at_ms=after_time,
                after_task_id=after_id,
                limit=_PAGE_SIZE,
            )
            for task in tasks:
                if task.owner_id == _OWNER:
                    await self._settle_active(task)
            if len(tasks) < _PAGE_SIZE:
                break
            after_time, after_id = tasks[-1].created_at_ms, tasks[-1].task_id
        after_id = ""
        while True:
            task_ids = await self.registry.database_tasks.query_conversion_staging_tasks(
                after_task_id=after_id, limit=_PAGE_SIZE
            )
            for task_id in task_ids:
                await self._retire_settled(task_id)
            if len(task_ids) < _PAGE_SIZE:
                break
            after_id = task_ids[-1]
        await reconcile_conversion_tools(self.registry, self.tools)

    async def _settle_active(self, task: Task) -> None:
        storage_call_id = accepted_conversion_storage_call(task)
        directory = os.path.join(self.scratch, task.task_id)
        failure: FilePublicationUncertainError | FileCleanupIncompleteError | None = None
        result: JSONDict | None
        try:
            result = await self._resolve_result(directory, task, "conversion-restart-publication")
        except FileCleanupIncompleteError as exception:
            failure = exception
            result = None
        except TERMINAL_RUNTIME_EXCEPTIONS as exception:
            failure = FilePublicationUncertainError(
                "The interrupted file conversion could not be verified.", cause=exception
            )
            result = None
        if result is not None:
            status = TaskStatus.COMPLETED
            error = None
        elif failure is None and task.cancellation_requested_at_ms is not None:
            status = TaskStatus.CANCELLED
            result = {"status": "cancelled"}
            error = None
        else:
            status = TaskStatus.FAILED
            if failure is None:
                interrupted = ApiError(
                    "The server restarted before the conversion was saved.",
                    code="file_conversion_interrupted",
                    http_status=409,
                )
                interrupted.public_message = interrupted.message
                error = project_public_exception(interrupted)
            else:
                error = project_public_exception(failure)
            result = {"error": error.message, "code": error.code}
        await settle_conversion_task(
            self.registry,
            self.tools,
            task,
            status,
            result=result,
            storage_call_id=storage_call_id,
            public_error=error,
        )
        if failure is None:
            await retire_conversion_job(directory, self.registry)

    async def _resolve_result(self, directory: str, task: Task, task_name: str) -> JSONDict | None:
        if "registration_file_id" in task.metadata:
            file_id = require_non_empty_str(
                task.metadata["registration_file_id"],
                label="Registration file ID",
                build_error=StateError,
            )
            record = await self.database_files.get_file_info_with_path(
                file_id, enforce_owner=True, user_id=task.user_id
            )
            if record is None:
                return None
            await run_joined_thread_call(
                partial(
                    require_catalog_file_content,
                    record,
                    storage_root=self.storage_root,
                    deadline=deadline_after(30.0),
                ),
                task_name=task_name,
                retain_resources_until_complete=True,
            )
            return registration_result(file_id, record["filename"])
        return await run_joined_thread_call(
            self._verify, directory, task, task_name=task_name, retain_resources_until_complete=True
        )

    def _verify(self, directory: str, task: Task) -> JSONDict | None:
        deadline = deadline_after(30.0)
        try:
            publication = ConversionPublication.read(directory, deadline)
        except (FileNotFoundError, StateError) as exception:
            if task.progress_details != CONVERSION_PUBLICATION_STARTED and (
                isinstance(exception, FileNotFoundError)
                or isinstance(exception.__cause__, FileNotFoundError)
            ):
                return None
            raise
        if publication.staged.root_path != directory:
            raise StateError("The staged conversion receipt belongs to a different task.")
        destination = publication.destination
        receipt = self.verify(
            destination.workspace_path,
            os.path.join(destination.workspace_path, *destination.virtual_path[1:].split("/")),
            publication.preconditions(deadline, FilePublicationRecovery.VERIFY),
            CancellationToken(task.cancellation_id, owner=_OWNER),
        )
        return publication.result(receipt) if receipt is not None else None

    async def _retire_settled(self, task_id: str) -> None:
        task = await self.registry.get(task_id, force_refresh=True)
        if (
            task is None
            or not task.status.is_terminal()
            or task.result is None
            or task.progress_details == CONVERSION_STAGING_RETIRED
        ):
            return
        storage_call_id = accepted_conversion_storage_call(task)
        directory = os.path.join(self.scratch, task_id)
        if (
            task.progress_details != CONVERSION_STAGING_RETIRABLE
            and task.result.get("code") in CONVERSION_RECOVERY_CODES
        ):
            try:
                verified = await self._resolve_result(directory, task, "conversion-restart-cleanup")
                if not await self.registry.database_tasks.record_conversion_recovery(
                    task_id, storage_call_id, recovered_result=verified
                ):
                    return
                await self.registry.clear_task_from_caches(task_id)
            except TERMINAL_RUNTIME_EXCEPTIONS as exception:
                _log_recovery_failure(exception)
                return
        await retire_conversion_job(directory, self.registry)


def _log_recovery_failure(exception: BaseException) -> None:
    log_handled_exception(
        get_logger(LOGGER_NAME),
        exception,
        message="Conversion recovery retained pending work.",
        operation=OPERATION,
        level="warning",
    )
