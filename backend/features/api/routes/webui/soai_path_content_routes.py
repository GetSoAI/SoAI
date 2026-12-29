"""SoAI - Conversation SoAI path content routes [backend/features/api/routes/webui/soai_path_content_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from fastapi import Depends, Query, Request, status
from starlette.responses import JSONResponse, Response

from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import SecurityError, ValidationError
from core.files.content_errors import FileContentChangedError
from core.serialization.json_parsing import parse_json_dict
from core.state.access import AccessAction
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.workspaces.soai_path_content_validation import validate_soai_path_content_part
from core.workspaces.soai_path_part_fields import source_reference_value, workspace_fingerprint
from features.api.routes.webui.conversation_attachments.content_response import (
    open_attachment_content_response,
    resolve_attachment_thumbnail_limit,
)
from features.api.routes.webui.soai_path_operation_scope import conversation_soai_path_scope
from features.api.routes.webui.soai_path_operation_validation import no_store_headers
from features.api.runtime.access_dependencies import require_action_dependencies
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import ApiContext, resolve_api_context
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.webui_attachments.soai_path_snapshot import (
    verify_soai_path_file,
)

__all__ = ("register_routes",)


def _unavailable_response() -> JSONResponse:
    return JSONResponse(
        content={"state": "unavailable"},
        status_code=status.HTTP_404_NOT_FOUND,
        headers=no_store_headers(),
    )


def register_routes(routers: ApiRouters) -> None:
    @routers.webui.api_route(
        "/conversations/{conv_id}/soai-paths/content",
        methods=["GET", "HEAD"],
        dependencies=require_action_dependencies(AccessAction.FILE_EXPLORER_READ),
    )
    async def get_soai_path_content(
        request: Request,
        conv_id: str,
        content_part: str = Query(min_length=1),
        download: int = Query(default=0, ge=0, le=1),
        thumbnail: int = Query(default=0, ge=0, le=1),
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> Response:
        pool = api_context.dependencies.file_content_pool
        try:
            stored = validate_soai_path_content_part(
                parse_json_dict(content_part, field="content_part")
            )
            deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
            scope = await conversation_soai_path_scope(
                request=request,
                conv_id=conv_id,
                current_user=current_user,
                api_context=api_context,
                deadline=deadline,
            )
            if (
                stored.get("entry_type") != "file"
                or workspace_fingerprint(stored) != scope.root_fingerprint
            ):
                return _unavailable_response()
            thumbnail_limit = resolve_attachment_thumbnail_limit(
                api_context.dependencies.config, download=download == 1, thumbnail=thumbnail == 1
            )
            title = source_reference_value(stored).rsplit("/", 1)[-1]
            opened = await verify_soai_path_file(
                pool=pool,
                effective_root=scope.effective_root_real,
                canonical=stored,
                deadline=deadline,
            )
            if opened is None:
                return _unavailable_response()
            return await open_attachment_content_response(
                descriptor=opened.descriptor,
                size_bytes=opened.blocks.size_bytes,
                filename=title,
                mime_type=None,
                download=download == 1,
                head_only=request.method == "HEAD",
                request_headers=request.headers,
                verified_blocks=opened.blocks,
                pool=pool,
                thumbnail_limit=thumbnail_limit,
                deadline=deadline,
            )
        except (OSError, SecurityError, ValidationError, FileContentChangedError):
            return _unavailable_response()
