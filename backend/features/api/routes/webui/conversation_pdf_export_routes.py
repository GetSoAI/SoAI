"""SoAI - Conversation PDF export WebUI routes [backend/features/api/routes/webui/conversation_pdf_export_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from dataclasses import replace

from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from core.browser.html_pdf_renderer import (
    PdfBrowserUnavailableError,
    require_pdf_browser_ready,
)
from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.task_groups import cancel_and_await
from core.errors.exception_logging import log_exception
from core.errors.exceptions import (
    ConflictError,
    InsufficientDiskSpaceError,
    PayloadTooLargeError,
    StateError,
    ValidationError,
)
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.state.access import AccessAction
from core.tasks.asyncio_task_spawner import create_tracked_and_track_task
from core.tasks.enums import TaskStatus
from core.timing.constants import CONTROL_TIMEOUT_SEC, LONG_IDLE_TIMEOUT_SEC
from core.timing.durations import seconds_to_ms
from features.api.routes.webui.conversation_pdf_export_download import (
    download_conversation_pdf_export,
)
from features.api.routes.webui.conversation_pdf_export_metadata import (
    parse_conversation_pdf_export_metadata,
    require_expected_conversation_pdf_digest,
)
from features.api.routes.webui.conversation_pdf_export_outcomes import (
    run_conversation_pdf_export_render_task,
    settle_cancelled_pdf_export,
)
from features.api.routes.webui.conversation_pdf_export_snapshot import (
    validate_conversation_pdf_export_snapshot,
)
from features.api.routes.webui.conversation_pdf_export_staging import (
    stage_conversation_pdf_export_upload,
)
from features.api.routes.webui.conversation_pdf_export_tasks import (
    create_admitted_conversation_pdf_export_task,
    fail_conversation_pdf_export_upload,
)
from features.api.routes.webui.people_chat_access import browser_people_session
from features.api.runtime.access_dependencies import require_action_dependencies
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import ApiContext, resolve_api_context
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.errors import (
    raise_server_error,
    raise_service_unavailable,
)
from features.api.runtime.responses import create_task_accepted_response
from features.api.runtime.task_api_errors import raise_api_error_with_task
from features.api.runtime.task_execution import finalize_task_safely
from features.conversation_export.artifacts import (
    build_conversation_pdf_artifact_paths,
    cleanup_conversation_pdf_task_directory,
    write_conversation_pdf_task_marker,
)
from features.conversation_export.settings import resolve_conversation_pdf_export_settings

__all__ = ("register_routes",)

LOGGER_NAME = "SoAI.features.api.conversation_pdf_export_routes"
OPERATION = "webui.conversation_pdf_export"
_ADMISSION_FAILURES: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *HANDLED_RUNTIME_EXCEPTIONS,
)


def register_routes(routers: ApiRouters) -> None:
    @routers.webui.post(
        "/conversations/export/pdf",
        status_code=202,
        dependencies=require_action_dependencies(AccessAction.OPENAI_API),
    )
    async def start_conversation_pdf_export(
        request: Request,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        settings = resolve_conversation_pdf_export_settings(api_context.dependencies.config)
        try:
            await require_pdf_browser_ready()
        except PdfBrowserUnavailableError as exception:
            raise_service_unavailable(
                request,
                str(exception),
                error_type=str(exception.code),
            )
        lifetime = AsyncExitStack()
        try:
            registry, task, trace_id = await create_admitted_conversation_pdf_export_task(
                request=request,
                api_context=api_context,
                current_user=current_user,
                settings=settings,
                lifetime=lifetime,
            )
        except _ADMISSION_FAILURES:
            await cancellation_cleanup(lifetime.aclose(), retain_resources_until_complete=True)
            raise
        paths = build_conversation_pdf_artifact_paths(settings.temp_dir, task.task_id)
        worker_ready: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        start_render = asyncio.Event()
        render_task: asyncio.Task[None] | None = None
        owns_directory = False

        async def render_after_handoff() -> None:
            try:
                worker_ready.set_result(None)
                try:
                    await start_render.wait()
                except asyncio.CancelledError:
                    if start_render.is_set():
                        await settle_cancelled_pdf_export(registry, task.task_id, paths)
                    raise
                await run_conversation_pdf_export_render_task(
                    api_context=api_context,
                    registry=registry,
                    task_id=task.task_id,
                    trace_id=trace_id,
                    settings=settings,
                    paths=paths,
                    metadata=metadata,
                    staged=staged,
                    user_id=current_user["id"],
                )
            finally:
                if start_render.is_set():
                    await cancellation_cleanup(
                        lifetime.aclose(), retain_resources_until_complete=True
                    )

        async def discard_staged_upload() -> None:
            await cancellation_cleanup(
                cancel_and_await((render_task,), task_label="unstarted PDF export"),
                retain_resources_until_complete=True,
            )
            if owns_directory:
                cleanup_conversation_pdf_task_directory(paths.task_dir)

        try:
            write_conversation_pdf_task_marker(paths.task_dir)
            owns_directory = True
            async with asyncio.timeout(LONG_IDLE_TIMEOUT_SEC):
                staged = await stage_conversation_pdf_export_upload(
                    request=request,
                    api_context=api_context,
                    task=task,
                    settings=settings,
                    paths=paths,
                )
            if await request.is_disconnected():
                raise ClientDisconnect()
            metadata = parse_conversation_pdf_export_metadata(staged.fields)
            if metadata.people_snapshot is not None:
                metadata = replace(
                    metadata, people_session=browser_people_session(request, current_user)
                )
            require_expected_conversation_pdf_digest(
                metadata.expected_html_sha256,
                staged.html_sha256,
                "PDF export HTML digest does not match.",
            )
            require_expected_conversation_pdf_digest(
                metadata.expected_cover_sha256,
                staged.cover_sha256,
                "PDF export cover digest does not match.",
            )
            await validate_conversation_pdf_export_snapshot(
                api_context=api_context,
                user_id=current_user["id"],
                metadata=metadata,
            )
            await require_pdf_browser_ready()
            async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
                render_task = await create_tracked_and_track_task(
                    render_after_handoff(),
                    name=f"conversation-pdf-export-{task.task_id}",
                    logger=get_logger(LOGGER_NAME),
                    cancellation_binder=api_context.dependencies.task_cancellation_binder,
                    cancellation_id=task.cancellation_id,
                    owner="conversation_pdf_export",
                    metadata={"task_id": task.task_id},
                    track_task=api_context.dependencies.application_control.track_background_task,
                )
                await asyncio.wait((worker_ready, render_task), return_when=asyncio.FIRST_COMPLETED)
                current = await registry.get(task.task_id, force_refresh=True)
                if await request.is_disconnected():
                    raise ClientDisconnect()
                if current is not None and current.cancellation_requested_at_ms is not None:
                    raise TaskCancelledError(task.cancellation_id)
                if (
                    current is None
                    or current.status.is_terminal()
                    or not worker_ready.done()
                    or render_task.done()
                    or render_task.cancelling()
                ):
                    raise StateError("PDF export worker could not take ownership.")
                start_render.set()
        except (asyncio.CancelledError, ClientDisconnect, TaskCancelledError) as exception:
            if not start_render.is_set():
                await discard_staged_upload()
                await finalize_task_safely(
                    registry=registry,
                    task_id=task.task_id,
                    status=TaskStatus.CANCELLED,
                    operation="webui.conversation_pdf_export.cancel_before_handoff",
                    trace_id=trace_id,
                    status_message="PDF export cancelled",
                )
            if not isinstance(exception, TaskCancelledError):
                raise
        except PdfBrowserUnavailableError as exception:
            await discard_staged_upload()
            await finalize_task_safely(
                registry=registry,
                task_id=task.task_id,
                status=TaskStatus.FAILED,
                operation="webui.conversation_pdf_export.browser_unavailable",
                trace_id=trace_id,
                error_code=exception.http_status,
                error_type=str(exception.code),
                error_message=str(exception),
                status_message="PDF export browser unavailable",
            )
            raise_api_error_with_task(
                request,
                exception.http_status,
                str(exception.code),
                "PDF export browser runtime is unavailable.",
                task_id=task.task_id,
            )
        except (
            ConflictError,
            InsufficientDiskSpaceError,
            PayloadTooLargeError,
            TimeoutError,
            ValidationError,
        ) as exception:
            await discard_staged_upload()
            return await fail_conversation_pdf_export_upload(
                request=request,
                registry=registry,
                task=task,
                trace_id=trace_id,
                exception=exception,
            )
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            await discard_staged_upload()
            await finalize_task_safely(
                registry=registry,
                task_id=task.task_id,
                status=TaskStatus.FAILED,
                operation="webui.conversation_pdf_export.stage_fail",
                trace_id=trace_id,
                error_code=500,
                error_message="PDF export upload failed.",
                status_message="PDF export upload failed",
            )
            log_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Conversation PDF export upload failed.",
                operation=OPERATION,
                trace_id=trace_id,
                details={"task_id": task.task_id},
            )
            raise_server_error(request, "Failed to stage PDF export.")
        finally:
            if not start_render.is_set():
                await cancellation_cleanup(lifetime.aclose(), retain_resources_until_complete=True)
        return create_task_accepted_response(
            task_id=task.task_id,
            commit_deadline_ts_ms=None,
            extra={
                "render_timeout_ms": seconds_to_ms(settings.supervision_timeout_sec),
                "download_url": f"/api/v1/webui/conversations/export/pdf/{task.task_id}/download",
            },
        )

    router = routers.webui
    router.get(
        "/conversations/export/pdf/{task_id}/download",
        dependencies=require_action_dependencies(AccessAction.OPENAI_API),
    )(download_conversation_pdf_export)
