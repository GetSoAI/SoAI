"""SoAI - Conversation SoAI path operation execution [backend/features/api/routes/webui/soai_path_operation_runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from fastapi import Request
from starlette.responses import JSONResponse, Response

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SecurityError, ValidationError
from core.files.content_errors import FileContentChangedError
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from features.api.routes.webui.conversation_attachments.content_response import (
    read_verified_preview,
)
from features.api.routes.webui.descriptor_content_response import open_descriptor_streaming_response
from features.api.routes.webui.soai_path_operation_resolution import (
    ResolvedSoaiPath,
    SoaiPathRouteTarget,
    resolve_soai_path_route_target,
    unavailable_soai_path_response,
)
from features.api.routes.webui.soai_path_operation_validation import (
    SoaiPathOperationRequest,
    no_store_headers,
)
from features.api.runtime.context import ApiContext
from features.api.runtime.current_user import CurrentUser
from features.api.runtime.webui_attachments.soai_path_snapshot import (
    VerifiedSoaiPathFile,
    close_verified_soai_path_file,
    load_verified_soai_path_folder_entries,
    verify_soai_path_file,
)

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline

__all__ = (
    "SoaiPathOperationRequest",
    "download_soai_path_response",
    "preview_soai_path_response",
    "read_soai_path_response",
)


async def preview_soai_path_response(
    *,
    request: Request,
    conv_id: str,
    body: SoaiPathOperationRequest,
    current_user: CurrentUser,
    api_context: ApiContext,
) -> JSONResponse:
    target = SoaiPathRouteTarget(request, conv_id, body, current_user, api_context)
    deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    resolved = await resolve_soai_path_route_target(target, deadline=deadline)
    if isinstance(resolved, JSONResponse):
        return resolved
    try:
        if resolved.canonical.get("entry_type") == "file":
            opened = await _open_resolved_file(target, resolved, deadline=deadline)
            if opened is None:
                return unavailable_soai_path_response()
            close_verified_soai_path_file(opened)
            return JSONResponse(
                content={"state": "available", "content_part": resolved.canonical},
                headers=no_store_headers(),
            )
        entries = await run_joined_thread_call(
            partial(
                load_verified_soai_path_folder_entries,
                effective_root=resolved.scope.effective_root_real,
                canonical=resolved.canonical,
                deadline=deadline,
            ),
            task_name="webui-soai-path-preview-folder",
            pool=api_context.dependencies.file_content_pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
    except (OSError, SecurityError, ValidationError):
        return unavailable_soai_path_response()
    if entries is None:
        return unavailable_soai_path_response()
    folder_max_entries = api_context.dependencies.config.get_int(
        "SERVER.WEBUI.SOAI_LINKS.PROJECTION_FOLDER_MAX_ENTRIES",
    )
    return JSONResponse(
        content={
            "state": "available",
            "content_part": resolved.canonical,
            "entries": [
                {
                    "name": entry.name,
                    "entry_type": entry.entry_type,
                    "size_bytes": entry.size_bytes,
                    "modified_at_ms": entry.modified_at_ms,
                }
                for entry in entries[:folder_max_entries]
            ],
        },
        headers=no_store_headers(),
    )


async def read_soai_path_response(
    *,
    request: Request,
    conv_id: str,
    body: SoaiPathOperationRequest,
    current_user: CurrentUser,
    api_context: ApiContext,
) -> JSONResponse:
    target = SoaiPathRouteTarget(request, conv_id, body, current_user, api_context)
    deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    file_target = await _open_file_soai_path_target(
        target,
        deadline=deadline,
        file_error_message="SoAI path read requires a file target.",
    )
    if isinstance(file_target, JSONResponse):
        return file_target
    resolved, opened = file_target
    try:
        preview = await run_joined_thread_call(
            read_verified_preview,
            opened.descriptor,
            opened.blocks,
            str(resolved.canonical["title"]),
            request.query_params.get("encoding") == "windows-1252",
            task_name="webui-soai-path-read-text",
            pool=api_context.dependencies.file_content_pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
    except (OSError, FileContentChangedError):
        return unavailable_soai_path_response()
    finally:
        close_verified_soai_path_file(opened)
    if "text" not in preview:
        return JSONResponse(
            {"state": "unavailable", "code": preview.get("code")}, headers=no_store_headers()
        )
    return JSONResponse(
        content={"state": "available", "content_part": resolved.canonical, **preview},
        headers=no_store_headers(),
    )


async def download_soai_path_response(
    *,
    request: Request,
    conv_id: str,
    body: SoaiPathOperationRequest,
    current_user: CurrentUser,
    api_context: ApiContext,
) -> Response:
    target = SoaiPathRouteTarget(request, conv_id, body, current_user, api_context)
    deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    file_target = await _open_file_soai_path_target(
        target,
        deadline=deadline,
        file_error_message="SoAI path download requires a file target.",
    )
    if isinstance(file_target, JSONResponse):
        return file_target
    _, opened = file_target
    transferred = False
    try:
        response = open_descriptor_streaming_response(
            descriptor=opened.descriptor,
            size_bytes=opened.blocks.size_bytes,
            filename="soai-path-download",
            mime_type="application/octet-stream",
            download=True,
            verified_blocks=opened.blocks,
        )
        transferred = True
        return response
    finally:
        if not transferred:
            close_verified_soai_path_file(opened)


async def _open_resolved_file(
    target: SoaiPathRouteTarget,
    resolved: ResolvedSoaiPath,
    *,
    deadline: MonotonicDeadline,
) -> VerifiedSoaiPathFile | None:
    return await verify_soai_path_file(
        pool=target.api_context.dependencies.file_content_pool,
        effective_root=resolved.scope.effective_root_real,
        canonical=resolved.canonical,
        deadline=deadline,
    )


async def _open_file_soai_path_target(
    target: SoaiPathRouteTarget,
    *,
    deadline: MonotonicDeadline,
    file_error_message: str,
) -> tuple[ResolvedSoaiPath, VerifiedSoaiPathFile] | JSONResponse:
    resolved = await resolve_soai_path_route_target(target, deadline=deadline)
    if isinstance(resolved, JSONResponse):
        return resolved
    if resolved.canonical.get("entry_type") != "file":
        raise ValidationError(file_error_message)
    try:
        opened = await _open_resolved_file(target, resolved, deadline=deadline)
    except (OSError, SecurityError, ValidationError):
        return unavailable_soai_path_response()
    if opened is None:
        return unavailable_soai_path_response()
    return resolved, opened
