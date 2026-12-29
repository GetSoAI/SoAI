"""SoAI - Authenticated file sharing and conversation imports [backend/features/api/routes/webui/file_share_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import uuid
from functools import partial

from fastapi import Depends, Request
from pydantic import Field
from starlette.responses import JSONResponse

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.upload_limits import UploadLimitType, resolve_upload_limit_bytes
from core.errors.exceptions import ValidationError
from core.files.workspace_virtual_paths import user_virtual_path_from_conversation_virtual_path
from core.meta.soai_v1 import SoAIV1StrictModel
from core.state.access import AccessAction
from core.tasks.cancellation_token_scope import cancellation_token_scope
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.workspaces.soai_path_link_codec import build_soai_path_token, extract_soai_path_tokens
from features.api.routes.file_explorer.route_scope_context import require_file_explorer_core_scoped
from features.api.runtime.access_dependencies import require_action_dependencies
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import ApiContext, resolve_api_context
from features.api.runtime.conversation_access import require_conversation_access
from features.api.runtime.conversation_workspace_scope import build_conversation_workspace_scope
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.file_share_publication import publish_shared_descriptor
from features.api.runtime.file_share_sources import (
    open_file_share_source,
    open_scoped_share_descriptor,
)
from features.api.runtime.request_disconnect import run_with_request_disconnect_watch

__all__ = ("register_routes",)


class FileShareImportRequest(SoAIV1StrictModel):
    token: str = Field(min_length=1, max_length=4096)


def register_routes(routers: ApiRouters) -> None:
    dependencies = require_action_dependencies(
        AccessAction.FILE_EXPLORER_READ, AccessAction.FILE_EXPLORER_WRITE
    )

    @routers.webui.post("/file-shares", dependencies=dependencies)
    async def share_file(
        request: Request,
        user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        scoped = require_file_explorer_core_scoped(
            request, api_context=api_context, current_user=user
        )
        maximum_bytes = resolve_upload_limit_bytes(
            api_context.dependencies.config, UploadLimitType.FILE
        )
        async with open_file_share_source(
            request, api_context, user, maximum_bytes, scoped.root_scope
        ) as source:
            async with cancellation_token_scope(
                api_context.dependencies.token_collection,
                api_context.dependencies.cancellation_history,
                api_context.dependencies.cancellation_event_bus,
                cancellation_id=f"file-share:{uuid.uuid4().hex}",
                owner="file_share",
            ) as cancellation:
                destination = await run_with_request_disconnect_watch(
                    request,
                    lambda _disconnect: publish_shared_descriptor(
                        api_context=api_context,
                        root_scope=scoped.root_scope,
                        descriptor=source.descriptor,
                        filename=source.filename,
                        maximum_bytes=maximum_bytes,
                        cancellation=cancellation,
                    ),
                    cancel_operation_on_disconnect=True,
                )
            return JSONResponse(
                {
                    "state": "available",
                    "token": build_soai_path_token(virtual_path=destination, label=source.filename),
                },
                headers={"Cache-Control": "no-store"},
            )

    @routers.webui.post("/conversations/{conv_id}/soai-links/import", dependencies=dependencies)
    async def import_link(
        request: Request,
        conv_id: str,
        body: FileShareImportRequest,
        user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        tokens = extract_soai_path_tokens(body.token)
        if len(tokens) != 1 or tokens[0].token != body.token:
            raise ValidationError("Import requires exactly one SoAI file link.")
        record = await require_conversation_access(
            request, api_context=api_context, conv_id=conv_id, user_id=user["id"]
        )
        scope = build_conversation_workspace_scope(
            current_user=user, conversation_record=record, api_context=api_context
        )
        source = tokens[0]
        source_within_conversation = await run_joined_thread_call(
            scope.contains_user_virtual_path,
            source.virtual_path,
            task_name="file-share-import-scope",
            pool=api_context.dependencies.file_content_pool,
            admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
            retain_resources_until_complete=True,
        )
        if source_within_conversation:
            return JSONResponse(
                {"state": "available", "token": source.token}, headers={"Cache-Control": "no-store"}
            )
        opened = await run_joined_thread_call(
            open_scoped_share_descriptor,
            scope.user_root_scope,
            source.virtual_path,
            task_name="file-share-import-open",
            pool=api_context.dependencies.file_content_pool,
            admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
            retain_resources_until_complete=True,
            cancelled_result_cleanup=lambda value: os.close(value.descriptor),
        )
        try:
            async with cancellation_token_scope(
                api_context.dependencies.token_collection,
                api_context.dependencies.cancellation_history,
                api_context.dependencies.cancellation_event_bus,
                cancellation_id=f"file-share:{uuid.uuid4().hex}",
                owner="file_share_import",
            ) as cancellation:
                destination = await run_with_request_disconnect_watch(
                    request,
                    lambda _disconnect: publish_shared_descriptor(
                        api_context=api_context,
                        root_scope=scope.effective_root_scope,
                        descriptor=opened.descriptor,
                        filename=os.path.basename(source.virtual_path),
                        maximum_bytes=resolve_upload_limit_bytes(
                            api_context.dependencies.config, UploadLimitType.FILE
                        ),
                        cancellation=cancellation,
                    ),
                    cancel_operation_on_disconnect=True,
                )
            virtual_path = await run_joined_thread_call(
                partial(
                    user_virtual_path_from_conversation_virtual_path,
                    user_root=scope.user_root_scope.root_path,
                    effective_workspace_root=scope.effective_root_real,
                    conversation_virtual_path=destination,
                    error_cls=ValidationError,
                ),
                task_name="file-share-import-token-path",
                pool=api_context.dependencies.file_content_pool,
                admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                retain_resources_until_complete=True,
            )
            return JSONResponse(
                {
                    "state": "available",
                    "token": build_soai_path_token(virtual_path=virtual_path, label=source.label),
                },
                headers={"Cache-Control": "no-store"},
            )
        finally:
            os.close(opened.descriptor)
