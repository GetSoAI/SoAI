"""SoAI - Conversation SoAI path open and token responses [backend/features/api/routes/webui/soai_path_operation_opening.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from fastapi import Request
from starlette.responses import JSONResponse

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SecurityError, ValidationError
from core.files.content_blocks import read_content_at
from core.files.content_errors import FileContentChangedError
from core.files.file_mime_metadata import MIME_SAMPLE_BYTES, resolve_file_preview_type
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.workspaces.soai_path_link_codec import build_soai_path_token
from features.api.routes.webui.soai_path_operation_resolution import (
    ResolvedSoaiPath,
    SoaiPathRouteTarget,
    resolve_soai_path_route_target,
    unavailable_soai_path_response,
    user_virtual_path_for_soai_path,
)
from features.api.routes.webui.soai_path_operation_validation import (
    SoaiPathOperationRequest,
    no_store_headers,
)
from features.api.runtime.context import ApiContext
from features.api.runtime.current_user import CurrentUser
from features.api.runtime.webui_attachments.soai_path_snapshot import (
    close_verified_soai_path_file,
    load_verified_soai_path_folder_entries,
    open_verified_soai_path_file_descriptor,
)

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline

__all__ = ("open_soai_path_response", "token_soai_path_response")


async def open_soai_path_response(
    *,
    request: Request,
    conv_id: str,
    body: SoaiPathOperationRequest,
    current_user: CurrentUser,
    api_context: ApiContext,
) -> JSONResponse:
    target = SoaiPathRouteTarget(request, conv_id, body, current_user, api_context)
    resolved = await _resolve_virtual_soai_path_for_opening(
        target,
        inspect_content=True,
    )
    if isinstance(resolved, JSONResponse):
        return resolved
    _, user_virtual_path, mime = resolved
    return JSONResponse(
        content={
            "state": "available",
            "virtual_path": user_virtual_path,
            "mime_type": mime,
        },
        headers=no_store_headers(),
    )


async def token_soai_path_response(
    *,
    request: Request,
    conv_id: str,
    body: SoaiPathOperationRequest,
    current_user: CurrentUser,
    api_context: ApiContext,
) -> JSONResponse:
    target = SoaiPathRouteTarget(request, conv_id, body, current_user, api_context)
    resolved = await _resolve_virtual_soai_path_for_opening(
        target,
        inspect_content=False,
    )
    if isinstance(resolved, JSONResponse):
        return resolved
    soai_path, user_virtual_path, _mime = resolved
    token = build_soai_path_token(
        virtual_path=user_virtual_path,
        label=str(soai_path.canonical.get("title") or "").strip() or None,
    )
    return JSONResponse(
        content={"state": "available", "token": token},
        headers=no_store_headers(),
    )


async def _resolve_virtual_soai_path_for_opening(
    target: SoaiPathRouteTarget,
    *,
    inspect_content: bool,
) -> tuple[ResolvedSoaiPath, str, str | None] | JSONResponse:
    deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    resolved = await resolve_soai_path_route_target(target, deadline=deadline)
    if isinstance(resolved, JSONResponse):
        return resolved
    try:
        user_virtual_path, mime = await run_joined_thread_call(
            partial(
                _verified_user_virtual_path,
                resolved,
                deadline=deadline,
                inspect_content=inspect_content,
            ),
            task_name="webui-soai-path-open-target",
            pool=target.api_context.dependencies.file_content_pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
    except (OSError, SecurityError, ValidationError, FileContentChangedError):
        return unavailable_soai_path_response()
    return resolved, user_virtual_path, mime


def _verified_user_virtual_path(
    resolved: ResolvedSoaiPath, *, deadline: MonotonicDeadline, inspect_content: bool
) -> tuple[str, str | None]:
    mime = None
    effective_root = resolved.scope.effective_root_real
    canonical = resolved.canonical
    if canonical.get("entry_type") == "folder":
        available = (
            load_verified_soai_path_folder_entries(
                effective_root=effective_root, canonical=canonical, deadline=deadline
            )
            is not None
        )
    else:
        opened = open_verified_soai_path_file_descriptor(
            effective_root=effective_root, canonical=canonical, deadline=deadline
        )
        available = opened is not None
        if opened is not None:
            try:
                if inspect_content:
                    sample = read_content_at(opened.descriptor, MIME_SAMPLE_BYTES, 0, opened.blocks)
                    mime = resolve_file_preview_type(
                        sample,
                        str(canonical["title"]),
                        None,
                        truncated=opened.blocks.size_bytes > len(sample),
                    )
            finally:
                close_verified_soai_path_file(opened)
    if not available:
        raise ValidationError("SoAI path target changed since attachment.")
    return user_virtual_path_for_soai_path(resolved.scope, canonical), mime
