"""SoAI - Conversation PDF export task helpers [backend/features/api/routes/webui/conversation_pdf_export_tasks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from typing import TYPE_CHECKING, NoReturn

from core.concurrency.cancellation_cleanup import wait_for_task_completion
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.errors.exceptions import ConflictError, InsufficientDiskSpaceError, PayloadTooLargeError
from core.errors.public_projection import project_public_error
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.locking import async_guarded_file_lock
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.tasks.enums import TaskStatus
from core.tasks.type_catalog import TASK_TYPE_CONVERSATION_PDF_EXPORT
from core.timing.constants import CONTROL_TIMEOUT_SEC
from features.api.runtime.errors import raise_rate_limit
from features.api.runtime.task_api_errors import raise_api_error_with_task
from features.api.runtime.task_creation_context import (
    create_working_task_from_request_context,
)
from features.api.runtime.task_execution import finalize_task_safely

if TYPE_CHECKING:
    from contextlib import AsyncExitStack

    from fastapi import Request

    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task
    from features.api.runtime.context import ApiContext
    from features.api.runtime.current_user import CurrentUser
    from features.conversation_export.settings import ConversationPdfExportSettings

__all__ = (
    "create_admitted_conversation_pdf_export_task",
    "fail_conversation_pdf_export_upload",
)


def _resolve_upload_failure_status(exception: BaseException) -> tuple[int, str, str]:
    if isinstance(exception, InsufficientDiskSpaceError):
        return exception.http_status, str(exception.code), "PDF export upload failed"
    if isinstance(exception, PayloadTooLargeError):
        return 413, "payload_too_large", "PDF export upload failed"
    if isinstance(exception, TimeoutError):
        return 504, "timeout", "PDF export upload timed out"
    if isinstance(exception, ConflictError):
        return 409, "conflict_error", "PDF export blocked"
    return 422, "invalid_request_error", "PDF export upload failed"


async def _enforce_conversation_pdf_export_admission(
    *,
    request: Request,
    api_context: ApiContext,
    current_user: CurrentUser,
    settings: ConversationPdfExportSettings,
) -> None:
    queries = api_context.dependencies.task_registry_queries
    user_count = await queries.count_active_by_user(
        current_user["id"],
        task_type=TASK_TYPE_CONVERSATION_PDF_EXPORT,
    )
    if user_count >= settings.max_active_per_user:
        raise_rate_limit(request, "A conversation PDF export is already running.")
    global_count = await queries.count_active_filtered(
        task_type=TASK_TYPE_CONVERSATION_PDF_EXPORT,
    )
    if global_count >= settings.max_active_global:
        raise_rate_limit(request, "Too many conversation PDF exports are running.")


async def _create_conversation_pdf_export_task(
    *,
    request: Request,
    api_context: ApiContext,
    task_id: str,
) -> tuple[TaskRegistryProtocol, Task, str | None]:
    created = await create_working_task_from_request_context(
        request=request,
        api_context=api_context,
        task_type=TASK_TYPE_CONVERSATION_PDF_EXPORT,
        task_id=task_id,
        status_message="Uploading PDF export",
        metadata={"operation": "conversation_pdf_export"},
        progress_total=100,
    )
    request.state.context.task_id = created.task.task_id
    return created.registry, created.task, created.trace_id


async def _admit_conversation_pdf_export_task(
    *,
    request: Request,
    api_context: ApiContext,
    current_user: CurrentUser,
    settings: ConversationPdfExportSettings,
    lifetime: AsyncExitStack,
) -> tuple[TaskRegistryProtocol, Task, str | None]:
    os.makedirs(settings.temp_dir, exist_ok=True)
    admission_lock_path = os.path.join(settings.temp_dir, "conversation-pdf-admission.lock")
    admitted: tuple[TaskRegistryProtocol, Task, str | None] | None = None
    try:
        async with async_guarded_file_lock(admission_lock_path, timeout=30.0):
            await _enforce_conversation_pdf_export_admission(
                request=request,
                api_context=api_context,
                current_user=current_user,
                settings=settings,
            )
            task_id = create_prefixed_hex_id("task")
            leases = api_context.dependencies.conversation_pdf_export_leases
            async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
                await lifetime.enter_async_context(leases.owners.lock(task_id))
            admitted = await _create_conversation_pdf_export_task(
                request=request,
                api_context=api_context,
                task_id=task_id,
            )
            return admitted
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        if admitted is not None:
            registry, task, trace_id = admitted
            await finalize_task_safely(
                registry=registry,
                task_id=task.task_id,
                status=TaskStatus.FAILED,
                operation="webui.conversation_pdf_export.admission_failure",
                trace_id=trace_id,
                error_code=504 if isinstance(exception, TimeoutError) else 500,
                error_message="PDF export admission failed.",
                status_message="PDF export admission failed",
            )
        raise


async def create_admitted_conversation_pdf_export_task(
    *,
    request: Request,
    api_context: ApiContext,
    current_user: CurrentUser,
    settings: ConversationPdfExportSettings,
    lifetime: AsyncExitStack,
) -> tuple[TaskRegistryProtocol, Task, str | None]:
    creation = create_ephemeral_task(
        _admit_conversation_pdf_export_task(
            request=request,
            api_context=api_context,
            current_user=current_user,
            settings=settings,
            lifetime=lifetime,
        ),
        name="conversation-pdf-export-admission",
        log_exceptions=False,
    )
    try:
        return await asyncio.shield(creation)
    except asyncio.CancelledError:
        await wait_for_task_completion(
            creation, retain_resources_until_complete=True, preserve_cancellation_requests=True
        )
        if not creation.cancelled() and creation.exception() is None:
            registry, task, trace_id = creation.result()
            await finalize_task_safely(
                registry=registry,
                task_id=task.task_id,
                status=TaskStatus.CANCELLED,
                operation="webui.conversation_pdf_export.cancel_during_admission",
                trace_id=trace_id,
                status_message="PDF export cancelled",
            )
        raise


async def fail_conversation_pdf_export_upload(
    *,
    request: Request,
    registry: TaskRegistryProtocol,
    task: Task,
    trace_id: str | None,
    exception: BaseException,
) -> NoReturn:
    http_status, error_type, status_message = _resolve_upload_failure_status(exception)
    if isinstance(exception, InsufficientDiskSpaceError):
        public_message = project_public_error(exception, trace_id=trace_id).message
    else:
        public_message = status_message if isinstance(exception, TimeoutError) else str(exception)
    await finalize_task_safely(
        registry=registry,
        task_id=task.task_id,
        status=TaskStatus.FAILED,
        operation="webui.conversation_pdf_export.upload_fail",
        trace_id=trace_id,
        error_code=http_status,
        error_type=error_type,
        error_message=public_message,
        status_message=status_message,
    )
    raise_api_error_with_task(
        request,
        http_status,
        error_type,
        public_message,
        task_id=task.task_id,
    )
