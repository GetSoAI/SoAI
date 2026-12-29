"""SoAI - Authenticated original file sources for sharing [backend/features/api/runtime/file_share_sources.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Literal

from pydantic import Field

from core.attachments.physical_attachment_files import (
    load_soai_file_record,
    open_verified_soai_file_descriptor,
)
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import NotFoundError, ValidationError
from core.files.content_types import content_type_extension, normalize_content_type
from core.files.rooted_paths import resolve_rooted_lexical_path
from core.files.staged_transfer import stage_chunks_to_temp_file
from core.files.storage_root_resolution import resolve_managed_files_storage_root
from core.files.temp_directory_scope import scoped_temp_directory
from core.files.upload_cleanup import cleanup_upload_artifacts
from core.files.workspace_descriptor import open_workspace_file_descriptor
from core.files.workspace_virtual_paths import conversation_virtual_path_from_real_path
from core.hardware.reservation_claims import claim_reserved_write
from core.logging.trace import get_logger
from core.meta.soai_v1 import SoAIV1StrictModel
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from features.api.routes.upload_streaming_reservations import StreamingUploadReservationPurpose
from features.api.routes.upload_streaming_single_file_request import (
    SingleFileUploadRequestSpec,
    stage_single_file_upload_request,
)
from features.api.routes.webui.conversation_attachments.physical_route_support import (
    require_physical_attachment_access,
)
from features.api.runtime.context import require_request_context_instance
from features.api.runtime.request_payloads import read_bounded_json_dict_payload_or_raise

if TYPE_CHECKING:
    from fastapi import Request

    from core.files.protocols_explorer import FileSystemRootScopeProtocol
    from core.files.workspace_descriptor import WorkspaceFileDescriptor
    from features.api.runtime.context import ApiContext
    from features.api.runtime.current_user import CurrentUser

__all__ = ("open_file_share_source", "open_scoped_share_descriptor")

LOGGER_NAME = "SoAI.features.api.file_share_sources"


class AttachmentShareRequest(SoAIV1StrictModel):
    type: Literal["attachment"]
    conversation_id: str = Field(min_length=1, max_length=256)
    attachment_id: str = Field(min_length=1, max_length=256)


class StudioShareRequest(SoAIV1StrictModel):
    type: Literal["studio"]
    task_id: str = Field(min_length=1, max_length=256)
    output_index: int = Field(ge=0, le=9)


class WorkspaceShareRequest(SoAIV1StrictModel):
    type: Literal["workspace", "tool"]
    path: str = Field(min_length=1, max_length=4096)


@dataclass(frozen=True, slots=True)
class FileShareSource:
    descriptor: int
    filename: str


def open_scoped_share_descriptor(
    root_scope: FileSystemRootScopeProtocol, virtual_path: str
) -> WorkspaceFileDescriptor:
    source = root_scope.resolve(virtual_path)
    canonical_path = conversation_virtual_path_from_real_path(
        root_scope.root_path, source, error_cls=ValidationError
    )
    return open_workspace_file_descriptor(
        root_scope.root_path, canonical_path, error_cls=ValidationError
    )


def _close_opened(opened: WorkspaceFileDescriptor) -> None:
    os.close(opened.descriptor)


def _stage_studio_bytes(api_context: ApiContext, directory: str, content: bytes) -> str:
    with api_context.dependencies.storage_manager.reserve_disk_space(
        path=directory,
        required_bytes=max(1, len(content)),
        operation="file_share.studio_stage",
        details={"purpose": "file_share"},
    ) as reservation:
        staged = stage_chunks_to_temp_file(
            (content,),
            temp_dir=directory,
            suffix="",
            max_bytes=len(content),
            on_chunk_write_scope=lambda size_bytes: claim_reserved_write(
                reservation, size_bytes=size_bytes
            ),
        )
    return staged.file_path


@asynccontextmanager
async def open_file_share_source(
    request: Request,
    api_context: ApiContext,
    user: CurrentUser,
    maximum_bytes: int,
    root_scope: FileSystemRootScopeProtocol,
) -> AsyncGenerator[FileShareSource]:
    pool = api_context.dependencies.file_content_pool
    descriptor: int | None = None
    temp_path: str | None = None
    try:
        if normalize_content_type(request.headers.get("content-type")) == "multipart/form-data":
            upload = await stage_single_file_upload_request(
                request,
                api_context=api_context,
                spec=SingleFileUploadRequestSpec(
                    subsystem="file_share",
                    owner="file_share",
                    logger=get_logger(LOGGER_NAME),
                    reservation_purpose=StreamingUploadReservationPurpose(
                        declared_operation="file_share.stage",
                        chunk_operation="file_share.stage_chunk",
                        declared_details={"purpose": "file_share"},
                        chunk_details={"purpose": "file_share"},
                    ),
                    required_fields=frozenset(),
                    allowed_fields=frozenset(),
                    maximum_bytes=maximum_bytes,
                ),
            )
            part = upload.parsed.files[0]
            temp_path = part.temp_path
            opened = await run_joined_thread_call(
                open_workspace_file_descriptor,
                os.path.dirname(temp_path),
                f"/{os.path.basename(temp_path)}",
                task_name="file-share-upload-open",
                pool=pool,
                admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                retain_resources_until_complete=True,
                cancelled_result_cleanup=_close_opened,
            )
            descriptor = opened.descriptor
            yield FileShareSource(descriptor, part.original_filename)
            return
        payload = await read_bounded_json_dict_payload_or_raise(
            request,
            max_body_bytes=16_384,
            invalid_json_message="File sharing requires valid JSON.",
            invalid_object_message="File sharing requires an object.",
            payload_too_large_message="The file sharing request is too large.",
            normalization_error_message="The file sharing request is invalid.",
            strict_utf8=True,
            reject_duplicate_keys=True,
        )
        if payload.get("type") in {"workspace", "tool"}:
            try:
                workspace = WorkspaceShareRequest.model_validate(payload)
            except ValueError as exception:
                raise ValidationError("The workspace file identity is invalid.") from exception

            def open_source() -> WorkspaceFileDescriptor:
                if workspace.type == "workspace":
                    return open_scoped_share_descriptor(root_scope, workspace.path)
                reported_path = resolve_rooted_lexical_path(
                    workspace.path, base_path=root_scope.root_path
                )
                return open_scoped_share_descriptor(
                    root_scope, root_scope.to_virtual_path(reported_path)
                )

            source = await run_joined_thread_call(
                open_source,
                task_name="share-workspace-open",
                pool=pool,
                admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                retain_resources_until_complete=True,
                cancelled_result_cleanup=_close_opened,
            )
            descriptor = source.descriptor
            yield FileShareSource(descriptor, os.path.basename(workspace.path))
            return
        if payload.get("type") == "studio":
            try:
                body = StudioShareRequest.model_validate(payload)
            except ValueError as exception:
                raise ValidationError(
                    "The saved output sharing identity is invalid."
                ) from exception
            snapshot = await api_context.dependencies.studio_artifacts.read(
                body.task_id,
                body.output_index,
                context=require_request_context_instance(request),
                timeout=LOCAL_IO_TIMEOUT_SEC,
                maximum_bytes=maximum_bytes,
            )
            async with scoped_temp_directory(
                directory=None, prefix=".soai-share-studio-", operation_label="share-studio"
            ) as directory:
                path = await run_joined_thread_call(
                    partial(_stage_studio_bytes, api_context, directory, snapshot.image_bytes),
                    task_name="share-studio-stage",
                    pool=pool,
                    admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                    retain_resources_until_complete=True,
                )
                opened = await run_joined_thread_call(
                    open_workspace_file_descriptor,
                    directory,
                    f"/{os.path.basename(path)}",
                    task_name="share-studio-open",
                    pool=pool,
                    admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                    retain_resources_until_complete=True,
                    cancelled_result_cleanup=_close_opened,
                )
                descriptor = opened.descriptor
                try:
                    yield FileShareSource(
                        descriptor,
                        os.path.basename(snapshot.workspace_path)
                        or f"image.{content_type_extension(snapshot.content_type) or 'png'}",
                    )
                finally:
                    os.close(descriptor)
                    descriptor = None
            return
        try:
            attachment_body = AttachmentShareRequest.model_validate(payload)
        except ValueError as exception:
            raise ValidationError("The attachment sharing identity is invalid.") from exception
        access = await require_physical_attachment_access(
            request,
            api_context=api_context,
            conv_id=attachment_body.conversation_id,
            attachment_id=attachment_body.attachment_id,
            user_id=user["id"],
        )
        record = await load_soai_file_record(
            api_context.dependencies.database_files,
            user_id=user["id"],
            attachment=access.attachment,
        )
        if record is None:
            raise NotFoundError("The original file is unavailable.")
        managed = await open_verified_soai_file_descriptor(
            resolve_managed_files_storage_root(
                api_context.dependencies.config, api_context.dependencies.files
            ),
            file_content_pool=pool,
            record=record,
            attachment=access.attachment,
        )
        descriptor = managed.descriptor
        yield FileShareSource(descriptor, str(access.attachment["filename"]))
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if temp_path is not None:
            await cleanup_upload_artifacts(temp_path=temp_path, permanent_path=None)
