"""SoAI - WebUI physical attachment file routes [backend/features/api/routes/webui/conversation_attachments/physical_file_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Query, Request
from starlette.responses import Response

from core.attachments.attachment_deletion import cleanup_unbound_attachment
from core.attachments.direct_upload_metadata import require_direct_upload_client_id
from core.attachments.physical_attachment_files import (
    load_soai_file_record,
    open_verified_soai_file_descriptor,
)
from core.errors.exceptions import ValidationError
from core.files.managed_storage_errors import FileStorageSecurityError
from core.files.storage_root_resolution import resolve_managed_files_storage_root
from core.logging.trace import get_logger
from core.timing.epoch import epoch_ms
from features.api.routes.webui.conversation_attachments.content_response import (
    open_attachment_content_response,
    resolve_attachment_thumbnail_limit,
)
from features.api.routes.webui.conversation_attachments.physical_events import (
    publish_physical_attachment,
)
from features.api.routes.webui.conversation_attachments.physical_route_support import (
    PHYSICAL_ATTACHMENT_ROUTE_EXCEPTIONS,
    raise_physical_attachment_route_error,
    require_physical_attachment_access,
)
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import (
    ApiContext,
    resolve_api_context,
)
from features.api.runtime.conversation_access import require_conversation_access_context
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.errors import raise_not_found

__all__ = ("register_physical_attachment_file_routes",)

LOGGER_NAME = "SoAI.features.api.physical_file_routes"


def register_physical_attachment_file_routes(routers: ApiRouters) -> None:
    @routers.webui.api_route(
        "/conversations/{conv_id}/attachments/{attachment_id}/content", methods=["GET", "HEAD"]
    )
    async def get_attachment_content(
        request: Request,
        conv_id: str,
        attachment_id: str,
        preview: bool = False,
        download: int = Query(0, ge=0, le=1),
        thumbnail: int = Query(0, ge=0, le=1),
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> Response:
        try:
            access = await require_physical_attachment_access(
                request,
                api_context=api_context,
                conv_id=conv_id,
                attachment_id=attachment_id,
                user_id=current_user["id"],
            )
            attachment = access.attachment
            thumbnail_limit = resolve_attachment_thumbnail_limit(
                api_context.dependencies.config, download=download == 1, thumbnail=thumbnail == 1
            )
            if thumbnail_limit is not None and attachment.get("preview_type") != "image":
                raise ValidationError("Attachment thumbnail requires an image attachment.")
            file_record = await load_soai_file_record(
                database_files=api_context.dependencies.database_files,
                user_id=current_user["id"],
                attachment=attachment,
            )
            if file_record is None:
                raise_not_found(request, "Attachment not found.")
            if thumbnail_limit is not None and file_record["size_bytes"] > thumbnail_limit:
                raise ValidationError("Attachment exceeds the image preview byte limit.")
            storage_root = resolve_managed_files_storage_root(
                api_context.dependencies.config,
                api_context.dependencies.files,
            )
            try:
                managed = await open_verified_soai_file_descriptor(
                    storage_root,
                    file_content_pool=api_context.dependencies.file_content_pool,
                    record=file_record,
                    attachment=attachment,
                    verification_cache=api_context.dependencies.file_content_verifications,
                    reuse_verified_blocks=True,
                )
            except FileStorageSecurityError:
                raise_not_found(request, "Attachment not found.")
            return await open_attachment_content_response(
                descriptor=managed.descriptor,
                size_bytes=managed.size_bytes,
                filename=str(attachment["filename"]),
                mime_type=str(attachment["mime_type"]),
                download=download == 1,
                preview=preview,
                windows_1252=request.query_params.get("encoding") == "windows-1252",
                head_only=request.method == "HEAD",
                request_headers=request.headers,
                verified_blocks=managed.verified_blocks,
                pool=api_context.dependencies.file_content_pool,
                thumbnail_limit=thumbnail_limit,
            )
        except PHYSICAL_ATTACHMENT_ROUTE_EXCEPTIONS as exception:
            raise_physical_attachment_route_error(
                request,
                exception,
                logger=get_logger(LOGGER_NAME),
            )

    @routers.webui.delete("/conversations/{conv_id}/attachments/{attachment_id}", status_code=204)
    async def delete_attachment(
        request: Request,
        conv_id: str,
        attachment_id: str,
        by_client_id: Annotated[int, Query(ge=0, le=1)] = 0,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> Response:
        try:
            user_id = current_user["id"]
            conversation = await require_conversation_access_context(
                request, api_context=api_context, conv_id=conv_id, user_id=user_id
            )
            dependencies = api_context.dependencies
            database_attachments = dependencies.database_conversation_attachments
            if by_client_id == 1:
                deletion_mark = await database_attachments.withdraw_attachment_upload(
                    conv_id=conversation.resolved_conv_id,
                    user_id=user_id,
                    client_attachment_id=require_direct_upload_client_id(attachment_id),
                    updated_at_ms=epoch_ms(),
                )
                if deletion_mark is not None:
                    await publish_physical_attachment(dependencies.event_bus, deletion_mark)
                return Response(status_code=204)
            deletion_mark = await database_attachments.mark_unbound_attachment_unused(
                conv_id=conversation.resolved_conv_id,
                user_id=user_id,
                attachment_id=attachment_id,
                updated_at_ms=epoch_ms(),
            )
            if deletion_mark is None:
                raise_not_found(request, "Attachment not found.")
            await cleanup_unbound_attachment(
                deletion_mark,
                database_attachments=database_attachments,
                event_bus=dependencies.event_bus,
                cancel_attachment_parse=dependencies.attachment_parse_tasks.cancel_and_wait,
                storage_root=resolve_managed_files_storage_root(
                    dependencies.config, dependencies.files
                ),
            )
            return Response(status_code=204)
        except PHYSICAL_ATTACHMENT_ROUTE_EXCEPTIONS as exception:
            raise_physical_attachment_route_error(
                request,
                exception,
                logger=get_logger(LOGGER_NAME),
            )
