"""SoAI - Verified conversation PDF export downloads [backend/features/api/routes/webui/conversation_pdf_export_download.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from contextlib import ExitStack

from fastapi import Depends, Request
from fastapi.responses import Response

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.files.content_blocks import verify_content_blocks
from core.files.content_errors import FileContentChangedError
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.tasks.enums import TaskStatus
from core.tasks.task_lock_control import task_lock_control
from core.tasks.type_catalog import TASK_TYPE_CONVERSATION_PDF_EXPORT
from core.timing.constants import (
    CONTROL_TIMEOUT_SEC,
    INTERACTIVE_TIMEOUT_SEC,
    LONG_IDLE_TIMEOUT_SEC,
    LONG_REQUEST_TIMEOUT_SEC,
)
from core.timing.durations import seconds_to_ms
from core.timing.epoch import epoch_ms
from core.validation.integers import is_positive_strict_int
from features.api.routes.tasks.task_visibility_rules import require_task_visibility
from features.api.routes.webui.conversation_pdf_export_snapshot import (
    validate_people_export_snapshot,
)
from features.api.routes.webui.descriptor_content_response import (
    open_descriptor_streaming_response,
    read_descriptor_range_header,
)
from features.api.routes.webui.people_chat_access import browser_people_session
from features.api.runtime.context import ApiContext, resolve_api_context
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.errors import (
    raise_gateway_timeout,
    raise_invalid_request,
    raise_not_found,
)
from features.conversation_export.artifacts import open_export_artifact
from features.conversation_export.settings import resolve_conversation_pdf_export_settings

__all__ = ("download_conversation_pdf_export",)


async def download_conversation_pdf_export(
    request: Request,
    task_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    api_context: ApiContext = Depends(resolve_api_context),
) -> Response:
    registry = api_context.dependencies.task_registry
    leases = api_context.dependencies.conversation_pdf_export_leases
    settings = resolve_conversation_pdf_export_settings(api_context.dependencies.config)
    pool = api_context.dependencies.file_content_pool
    deadline = deadline_after(CONTROL_TIMEOUT_SEC)
    with ExitStack() as descriptor_owner, ExitStack() as reader_owner:
        reader = ExitStack()
        reader_owner.callback(reader.close)
        try:
            async with (
                asyncio.timeout_at(deadline.deadline_monotonic),
                task_lock_control(registry, task_id),
            ):
                task = await registry.get(task_id, force_refresh=True)
                if task is None:
                    raise_not_found(request, "PDF export task was not found.")
                require_task_visibility(request, task, current_user)
                if task.task_type != TASK_TYPE_CONVERSATION_PDF_EXPORT:
                    raise_invalid_request(request, "Task is not a conversation PDF export.")
                if task.status is not TaskStatus.COMPLETED or task.result is None:
                    raise_invalid_request(request, "PDF export is not ready.")
                if "people_snapshot" in task.result or "people_thread_id" in task.result:
                    thread_id = task.result.get("people_thread_id")
                    version = task.result.get("people_snapshot")
                    if (
                        not isinstance(thread_id, str)
                        or not isinstance(version, str)
                        or task.user_id != current_user["id"]
                    ):
                        raise_not_found(request, "PDF export artifact is unavailable.")
                    await validate_people_export_snapshot(
                        api_context,
                        current_user["id"],
                        browser_people_session(request, current_user),
                        thread_id,
                        version,
                    )
                completed_at_ms = task.completed_at_ms
                if completed_at_ms is None or (
                    epoch_ms() >= completed_at_ms + seconds_to_ms(settings.artifact_retention_sec)
                ):
                    raise_not_found(request, "PDF export artifact has expired.")
                recorded_path = task.result.get("pdf_path")
                expected_size = task.result.get("pdf_size_bytes")
                digest = task.result.get("sha256")
                if (
                    not isinstance(recorded_path, str)
                    or not is_positive_strict_int(expected_size)
                    or not isinstance(digest, str)
                    or not is_canonical_sha256_hexdigest(digest)
                ):
                    raise_not_found(request, "PDF export artifact is unavailable.")
                filename = task.result.get("filename")
                descriptor, identity = await run_joined_thread_call(
                    open_export_artifact,
                    settings.temp_dir,
                    task.task_id,
                    recorded_path,
                    task_name="open-pdf-export-artifact",
                    pool=pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    preserve_cancellation_requests=True,
                    cancelled_result_cleanup=lambda opened: os.close(opened[0]),
                )
                descriptor_owner.callback(os.close, descriptor)
                reader.enter_context(leases.read(task_id))
            if identity.size != expected_size:
                raise_not_found(request, "PDF export artifact is unavailable.")
            cache = api_context.dependencies.file_content_verifications
            cache_key = f"pdf:{task_id}:{digest}:{identity!r}"
            verified = cache.get(cache_key)
            if verified is None:
                verified = await verify_content_blocks(
                    descriptor,
                    expected_size=expected_size,
                    expected_sha256=digest,
                    expected_identity=identity,
                    pool=pool,
                    deadline=deadline_after(LONG_REQUEST_TIMEOUT_SEC),
                )
                cache.put(cache_key, verified)
        except FileNotFoundError:
            raise_not_found(request, "PDF export artifact has expired.")
        except FileContentChangedError:
            raise_not_found(request, "PDF export artifact is unavailable.")
        except TimeoutError:
            raise_gateway_timeout(request, "PDF export verification timed out.")

        response = open_descriptor_streaming_response(
            descriptor=descriptor,
            size_bytes=verified.size_bytes,
            filename=filename if isinstance(filename, str) and filename else "conversation.pdf",
            mime_type="application/pdf",
            download=True,
            range_header=read_descriptor_range_header(request.headers),
            expected_identity=identity,
            verified_blocks=verified,
            release=reader.close,
            send_timeout_sec=INTERACTIVE_TIMEOUT_SEC,
            delivery_timeout_sec=LONG_IDLE_TIMEOUT_SEC,
        )
        descriptor_owner.pop_all()
        if response.status_code != 416:
            reader_owner.pop_all()
        return response
