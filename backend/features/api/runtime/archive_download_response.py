"""SoAI - ZIP archive ownership through HTTP response handoff [backend/features/api/runtime/archive_download_response.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable
from threading import Event
from typing import TYPE_CHECKING

from starlette.requests import ClientDisconnect

from core.archives.zip_writing import remove_completed_zip_archive
from core.concurrency.cancellation_cleanup import (
    current_task_has_pending_cancellation,
    uncancel_and_wait,
)
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_exception
from core.errors.exceptions import SecurityError, StateError
from core.hardware.reservation_exceptions import preserve_primary_exception_cleanup_failure
from core.logging.trace import get_logger
from core.runtime.request_trace_id import get_request_trace_id
from features.api.runtime.errors import raise_service_unavailable
from features.api.runtime.request_disconnect import run_with_request_disconnect_watch
from features.api.runtime.temporary_file_response import TemporaryFileResponse

if TYPE_CHECKING:
    from fastapi import Request

    from core.archives.zip_creation_models import ZipArchiveResult

__all__ = ("prepare_archive_download_response",)

LOGGER_NAME = "SoAI.features.api.archive_download_response"
OPERATION = "api_runtime.archive_download_response.cleanup"


async def prepare_archive_download_response(
    request: Request,
    create_archive: Callable[[Event], Awaitable[ZipArchiveResult]],
    *,
    cancel_operation_on_disconnect: bool = False,
) -> TemporaryFileResponse:
    completed_archive: ZipArchiveResult | None = None

    async def prepare(cancellation_event: Event) -> ZipArchiveResult:
        nonlocal completed_archive
        completed_archive = await create_archive(cancellation_event)
        return completed_archive

    try:
        result = await run_with_request_disconnect_watch(
            request, prepare, cancel_operation_on_disconnect=cancel_operation_on_disconnect
        )
        if cancel_operation_on_disconnect:
            disconnected = await request.is_disconnected()
            if current_task_has_pending_cancellation():
                raise asyncio.CancelledError()
            if disconnected:
                raise ClientDisconnect()
        if result is None:
            raise_service_unavailable(request, "The archive preparation returned no archive.")
        response = TemporaryFileResponse(
            result,
            media_type="application/zip",
        )
        completed_archive = None
        return response
    finally:
        if completed_archive is not None:
            primary_exception = sys.exception()
            try:
                await uncancel_and_wait(
                    run_joined_thread_call(
                        remove_completed_zip_archive,
                        completed_archive,
                        task_name="archive-download-response-cleanup",
                        retain_resources_until_complete=True,
                    ),
                    retain_resources_until_complete=True,
                )
            except (OSError, StateError, SecurityError) as cleanup_exception:
                log_exception(
                    get_logger(LOGGER_NAME),
                    cleanup_exception,
                    message="Could not remove a prepared download archive.",
                    operation=OPERATION,
                    trace_id=get_request_trace_id(request),
                )
                preserve_primary_exception_cleanup_failure(
                    primary_exception, cleanup_exception, cleanup_action="Download archive cleanup"
                )
