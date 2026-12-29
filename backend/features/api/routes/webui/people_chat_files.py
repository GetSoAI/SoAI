"""SoAI - Private attachment publication and delivery [backend/features/api/routes/webui/people_chat_files.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import uuid
from contextlib import ExitStack

from fastapi import Request
from starlette.responses import JSONResponse, Response

from core.attachments.direct_upload_metadata import resolve_direct_upload_display_name
from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.upload_limits import UploadLimitType, resolve_upload_limit_bytes
from core.errors.exceptions import StateError
from core.files.anchored_directory import (
    ensure_anchored_directory,
    open_anchored_workspace,
    read_anchored_workspace_identity,
)
from core.files.commit_preconditions import FileCommitPreconditions
from core.files.commit_receipt import FileCommitReceipt
from core.files.content_blocks import verify_content_blocks
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.file_mime_metadata import read_descriptor_content_type
from core.files.managed_storage_errors import FileStorageSecurityError
from core.files.operations import async_remove_if_exists
from core.logging.trace import get_logger
from core.people_chat.content import attachment_path, open_private_attachment, private_identity
from core.people_chat.identity import PeopleSession
from core.people_chat.uploads import UploadContent, UploadIntent
from core.timing.constants import (
    INTERACTIVE_TIMEOUT_SEC,
    LONG_IDLE_TIMEOUT_SEC,
    LONG_REQUEST_TIMEOUT_SEC,
)
from core.types.json import JSONDict
from features.api.routes.upload_streaming_multipart_models import StreamingStagedPart
from features.api.routes.upload_streaming_reservations import StreamingUploadReservationPurpose
from features.api.routes.upload_streaming_single_file_request import (
    SingleFileUploadRequestSpec,
    stage_single_file_upload_request,
)
from features.api.routes.webui.conversation_attachments.content_response import (
    read_verified_preview,
)
from features.api.routes.webui.descriptor_content_response import (
    open_descriptor_metadata_response,
    open_descriptor_streaming_response,
    open_descriptor_thumbnail_response,
    read_descriptor_range_header,
)
from features.api.runtime.context import ApiContext
from features.api.runtime.errors import raise_gateway_timeout, raise_not_found
from features.file_explorer.secure_ops.staged_upload_commit import commit_staged_upload

LOGGER_NAME = "SoAI.features.api.people_chat_files"


def _prepare_upload(
    part: StreamingStagedPart, root: str, deadline: MonotonicDeadline
) -> FileCommitPreconditions:
    ensure_anchored_directory(os.path.dirname(root), root, deadline=deadline)
    parent, name = os.path.split(part.temp_path)
    with open_anchored_workspace(parent, deadline=deadline) as directory:
        descriptor = directory.open_file(name)
        try:
            source = FileCommitReceipt(
                parent, name, directory.identity, private_identity(descriptor), part.content_sha256
            )
        finally:
            os.close(descriptor)
    return FileCommitPreconditions(
        source, read_anchored_workspace_identity(root, deadline=deadline), deadline
    )


def _verify_publication(receipt: FileCommitReceipt) -> None:
    descriptor, identity = open_private_attachment(receipt.root_path, receipt.relative_path)
    try:
        if identity != receipt.file_identity:
            raise FileContentChangedError("Attachment changed during publication.")
    finally:
        os.close(descriptor)


async def upload_attachment(
    request: Request,
    context: ApiContext,
    session: PeopleSession,
    thread_id: str,
    request_id: str,
    boot_id: str,
) -> JSONDict:
    deps = context.dependencies
    database = deps.database_people_chat
    storage = deps.private_storage
    intent = UploadIntent(
        thread_id,
        request_id,
        boot_id,
        resolve_upload_limit_bytes(deps.config, UploadLimitType.FILE),
    )
    await database.upload(session, intent)
    staged = await stage_single_file_upload_request(
        request,
        api_context=context,
        spec=SingleFileUploadRequestSpec(
            subsystem="attachment_upload",
            owner="people_upload",
            logger=get_logger(LOGGER_NAME),
            reservation_purpose=StreamingUploadReservationPurpose(
                declared_operation="webui.people.stage",
                chunk_operation="webui.people.stage_chunk",
                declared_details={"purpose": "people_upload"},
                chunk_details={"purpose": "people_upload"},
            ),
            required_fields=frozenset(),
            allowed_fields=frozenset(),
            maximum_bytes=intent.maximum_bytes,
        ),
    )
    part = staged.parsed.files[0]
    try:
        content = UploadContent(
            resolve_direct_upload_display_name("", part.original_filename),
            part.size_bytes,
            part.content_sha256,
        )
        existing = await database.upload(session, intent, content)
        if existing is not None:
            return existing
        key = uuid.uuid4().hex
        destination = attachment_path(storage.people_root, key)
        deadline = deadline_after(LONG_REQUEST_TIMEOUT_SEC)
        async with storage.locks.lock_many_before((destination,), deadline):
            preconditions = await run_joined_thread_call(
                _prepare_upload,
                part,
                storage.people_root,
                deadline,
                task_name="prepare-people-upload",
                pool=deps.file_content_pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
            receipt = await commit_staged_upload(
                source_path=part.temp_path,
                destination_path=destination,
                destination_root=storage.people_root,
                expected_size=content.size,
                expected_sha256=content.digest,
                file_content_pool=deps.file_content_pool,
                token=CancellationToken(staged.cancellation_id),
                storage_manager=deps.storage_manager,
                allow_symlinks=False,
                preconditions=preconditions,
            )
            await run_joined_thread_call(
                _verify_publication,
                receipt,
                task_name="verify-people-upload",
                pool=deps.file_content_pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
            result = await database.upload(session, intent, content, key)
            if result is None:
                raise StateError("Attachment settlement has no receipt.")
            return result
    finally:
        await async_remove_if_exists(part.temp_path, raise_on_failure=True)


async def attachment_response(
    request: Request,
    context: ApiContext,
    session: PeopleSession,
    thread_id: str,
    attachment_id: str,
    thumbnail: bool,
    preview: bool = False,
) -> Response:
    deps = context.dependencies
    storage = deps.private_storage
    grant = await deps.database_people_chat.grant(session, thread_id, attachment_id)
    content = grant.content
    deadline = deadline_after(LONG_REQUEST_TIMEOUT_SEC)
    pool = deps.file_content_pool
    try:
        path = attachment_path(storage.people_root, attachment_id)
        async with storage.locks.lock_many_before((path,), deadline):
            with ExitStack() as owner:
                descriptor, identity = await run_joined_thread_call(
                    open_private_attachment,
                    storage.people_root,
                    attachment_id,
                    task_name="open-people-attachment",
                    pool=pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    preserve_cancellation_requests=True,
                    cancelled_result_cleanup=lambda opened: os.close(opened[0]),
                )
                owner.callback(os.close, descriptor)
                cache = deps.file_content_verifications
                cache_key = f"people:{attachment_id}:{content.digest}:{identity!r}"
                verified = cache.get(cache_key)
                if verified is None:
                    verified = await verify_content_blocks(
                        descriptor,
                        expected_size=content.size,
                        expected_sha256=content.digest,
                        expected_identity=identity,
                        pool=pool,
                        deadline=deadline,
                    )
                    cache.put(cache_key, verified)
                if (
                    verified.size_bytes != content.size
                    or grant
                    != await deps.database_people_chat.grant(session, thread_id, attachment_id)
                ):
                    raise_not_found(request, "Attachment is unavailable.")
                require_descriptor_snapshot_identity(descriptor, identity)
                if thumbnail:
                    maximum = deps.config.get_int("SERVER.WEBUI.PROVIDER_IMAGE.MAX_SOURCE_BYTES")
                    owner.pop_all()
                    response = await open_descriptor_thumbnail_response(
                        descriptor=descriptor,
                        filename=content.name,
                        maximum_bytes=maximum,
                        pool=pool,
                        expected_identity=identity,
                        verified_blocks=verified,
                        head_only=request.method == "HEAD",
                        deadline=deadline,
                    )
                    if grant != await deps.database_people_chat.grant(
                        session, thread_id, attachment_id
                    ):
                        raise_not_found(request, "Attachment is unavailable.")
                    return response
                if preview and request.method == "GET" and "range" not in request.headers:
                    payload = await run_joined_thread_call(
                        read_verified_preview,
                        descriptor,
                        verified,
                        content.name,
                        request.query_params.get("encoding") == "windows-1252",
                        pool=pool,
                        admission_deadline=deadline,
                        task_name="people-attachment-preview",
                        retain_resources_until_complete=True,
                    )
                    if grant != await deps.database_people_chat.grant(
                        session, thread_id, attachment_id
                    ):
                        raise_not_found(request, "Attachment is unavailable.")
                    return JSONResponse(payload, headers={"Cache-Control": "no-store"})
                mime_type = await run_joined_thread_call(
                    read_descriptor_content_type,
                    descriptor,
                    content.name,
                    None,
                    task_name="inspect-people-attachment",
                    pool=pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    preserve_cancellation_requests=True,
                )
                require_descriptor_snapshot_identity(descriptor, identity)
                if request.method == "HEAD":
                    response = open_descriptor_metadata_response(
                        descriptor=descriptor,
                        size_bytes=content.size,
                        filename=content.name,
                        mime_type=mime_type,
                        download=True,
                    )
                else:
                    response = open_descriptor_streaming_response(
                        descriptor=descriptor,
                        size_bytes=content.size,
                        filename=content.name,
                        mime_type=mime_type,
                        download=True,
                        range_header=read_descriptor_range_header(request.headers),
                        expected_identity=identity,
                        verified_blocks=verified,
                        send_timeout_sec=INTERACTIVE_TIMEOUT_SEC,
                        delivery_timeout_sec=LONG_IDLE_TIMEOUT_SEC,
                    )
                owner.pop_all()
                return response
    except (FileContentChangedError, FileStorageSecurityError, FileNotFoundError):
        raise_not_found(request, "Attachment is unavailable.")
    except TimeoutError:
        raise_gateway_timeout(request, "Attachment verification timed out.")


__all__ = ("upload_attachment", "attachment_response")
