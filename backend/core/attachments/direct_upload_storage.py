"""SoAI - Direct attachment byte storage [backend/core/attachments/direct_upload_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import uuid
from contextlib import nullcontext
from functools import partial
from typing import TYPE_CHECKING

from core.attachments.direct_upload_persistence import (
    StoredDirectAttachmentUpload,
    build_stored_direct_attachment_upload,
    move_direct_attachment_to_storage,
)
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.byte_sizes import MIB_BYTES
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exceptions import ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.file_mime_metadata import read_descriptor_content_type
from core.files.generated_names import generated_upload_filename, normalize_upload_suffix
from core.files.move_errors import MoveFileCommittedError
from core.files.move_with_cancellation import MoveFileCommittedAfterCancellationError
from core.files.temp_files import create_secure_temp_binary_handle
from core.files.upload_cleanup import cleanup_upload_artifacts
from core.filesystem.file_sync import flush_and_fsync_file
from core.filesystem.open_files import open_binary
from core.hardware.reservation_claims import claim_reserved_write
from core.timing.constants import CONTROL_TIMEOUT_SEC

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.hardware.protocols_storage import (
        DiskSpaceReservationLeaseProtocol,
        StorageManagerProtocol,
    )
    from core.tasks.protocols import (
        CancellationEventBusProtocol,
        CancellationHistoryProtocol,
        TokenCollectionProtocol,
    )

__all__ = (
    "store_direct_attachment_upload",
    "store_staged_direct_attachment_upload",
)

_UPLOAD_CHUNK_BYTES = MIB_BYTES
OPERATION_DIRECT_ATTACHMENT_UPLOAD_FAILURE = "chat.direct_attachment_upload.failure"


def _write_temp_upload_chunk(
    handle: io.BufferedRandom,
    chunk: bytes,
    *,
    temp_path: str,
    storage_manager: StorageManagerProtocol,
    declared_reservation: DiskSpaceReservationLeaseProtocol | None,
) -> None:
    chunk_length = len(chunk)
    with (
        nullcontext(declared_reservation)
        if declared_reservation is not None
        else storage_manager.reserve_disk_space(
            path=temp_path,
            required_bytes=chunk_length,
            operation="chat.direct_attachment_upload.temp",
            details={
                "purpose": "chat_direct_attachment_temp_chunk",
                "temp_path": temp_path,
                "chunk_bytes": chunk_length,
            },
        )
    ) as reservation:
        with claim_reserved_write(reservation, size_bytes=chunk_length):
            if handle.write(chunk) != chunk_length:
                raise OSError("Attachment upload chunk was not fully written.")
            flush_and_fsync_file(handle)


async def _stream_bytes_to_temp_path(
    *,
    read_chunk: Callable[[int], Awaitable[bytes]],
    max_bytes: int,
    temp_path: str,
    handle: io.BufferedRandom,
    storage_manager: StorageManagerProtocol,
    declared_reservation: DiskSpaceReservationLeaseProtocol | None,
    file_content_pool: BoundedBlockingPool,
) -> tuple[int, str]:
    total = 0
    digest = hashlib.sha256()
    while True:
        try:
            chunk = await asyncio.wait_for(
                read_chunk(_UPLOAD_CHUNK_BYTES),
                timeout=float(CONTROL_TIMEOUT_SEC),
            )
        except TimeoutError as exception:
            raise ValidationError("Attachment upload stream read timed out.") from exception
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValidationError(
                f"Uploaded file exceeds the configured limit of {max_bytes} bytes.",
            )
        await run_joined_thread_call(
            partial(
                _write_temp_upload_chunk,
                handle,
                chunk,
                temp_path=temp_path,
                storage_manager=storage_manager,
                declared_reservation=declared_reservation,
            ),
            task_name="attachment-upload-write-chunk",
            pool=file_content_pool,
            admission_deadline=deadline_after(float(CONTROL_TIMEOUT_SEC)),
            retain_resources_until_complete=True,
        )
        digest.update(chunk)
    if total <= 0:
        raise ValidationError("Uploaded file is empty.")
    return total, digest.hexdigest()


def _validate_declared_size(declared_size: int | None, *, max_bytes: int) -> int | None:
    if declared_size is None or declared_size <= 0:
        return None
    if declared_size > max_bytes:
        raise ValidationError(f"Uploaded file exceeds the configured limit of {max_bytes} bytes.")
    return declared_size


async def store_direct_attachment_upload(
    *,
    read_chunk: Callable[[int], Awaitable[bytes]],
    declared_size: int | None,
    declared_content_type: str | None,
    display_name: str,
    storage_root: str,
    max_bytes: int,
    storage_manager: StorageManagerProtocol,
    token_collection: TokenCollectionProtocol,
    cancellation_history: CancellationHistoryProtocol,
    cancellation_event_bus: CancellationEventBusProtocol,
    cancellation_id: str,
    file_content_pool: BoundedBlockingPool,
) -> StoredDirectAttachmentUpload:
    handle, temp_path = create_secure_temp_binary_handle(
        directory=None,
        prefix=".soai-chat-attachment-",
        suffix=normalize_upload_suffix(display_name),
    )
    staged = False
    try:
        with handle:
            validated_size = _validate_declared_size(declared_size, max_bytes=max_bytes)
            with (
                storage_manager.reserve_disk_space(
                    path=temp_path,
                    required_bytes=validated_size,
                    operation="chat.direct_attachment_upload.temp_declared",
                    details={
                        "purpose": "chat_direct_attachment_temp_stream",
                        "temp_path": temp_path,
                        "declared_size_bytes": validated_size,
                    },
                )
                if validated_size is not None
                else nullcontext()
            ) as reservation:
                size_bytes, content_sha256 = await _stream_bytes_to_temp_path(
                    read_chunk=read_chunk,
                    max_bytes=max_bytes,
                    temp_path=temp_path,
                    handle=handle,
                    storage_manager=storage_manager,
                    declared_reservation=reservation,
                    file_content_pool=file_content_pool,
                )
        staged = True
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        raise coerce_to_soai_error(
            exception, operation=OPERATION_DIRECT_ATTACHMENT_UPLOAD_FAILURE
        ) from exception
    finally:
        if not staged:
            await cleanup_upload_artifacts(temp_path=temp_path, permanent_path=None)
    return await store_staged_direct_attachment_upload(
        staged_path=temp_path,
        staged_size=size_bytes,
        staged_sha256=content_sha256,
        declared_content_type=declared_content_type,
        display_name=display_name,
        storage_root=storage_root,
        max_bytes=max_bytes,
        storage_manager=storage_manager,
        token_collection=token_collection,
        cancellation_history=cancellation_history,
        cancellation_event_bus=cancellation_event_bus,
        cancellation_id=cancellation_id,
        file_content_pool=file_content_pool,
    )


def _read_staged_content_type(
    path: str, expected_size: int, filename: str, declared_content_type: str | None
) -> str:
    with open_binary(path, mode="rb") as handle:
        descriptor = handle.fileno()
        if os.fstat(descriptor).st_size != expected_size:
            raise ValidationError("Staged attachment size changed before storage.")
        return read_descriptor_content_type(descriptor, filename, declared_content_type)


async def store_staged_direct_attachment_upload(
    *,
    staged_path: str,
    staged_size: int,
    staged_sha256: str,
    declared_content_type: str | None,
    display_name: str,
    storage_root: str,
    max_bytes: int,
    storage_manager: StorageManagerProtocol,
    token_collection: TokenCollectionProtocol,
    cancellation_history: CancellationHistoryProtocol,
    cancellation_event_bus: CancellationEventBusProtocol,
    cancellation_id: str,
    file_content_pool: BoundedBlockingPool,
) -> StoredDirectAttachmentUpload:
    suffix = normalize_upload_suffix(display_name)
    file_id = f"file-{uuid.uuid4().hex}"
    permanent_path: str | None = None
    published = False
    try:
        permanent_path = os.path.join(
            storage_root, generated_upload_filename(file_id, f"attachment{suffix}", storage_root)
        )
        validated_size = _validate_declared_size(staged_size, max_bytes=max_bytes)
        if validated_size is None or validated_size != staged_size:
            raise ValidationError("Staged attachment size is invalid.")
        effective_content_type = await run_joined_thread_call(
            _read_staged_content_type,
            staged_path,
            staged_size,
            display_name,
            declared_content_type,
            task_name="attachment-upload-mime",
            pool=file_content_pool,
            admission_deadline=deadline_after(float(CONTROL_TIMEOUT_SEC)),
            retain_resources_until_complete=True,
        )
        await move_direct_attachment_to_storage(
            temp_path=staged_path,
            permanent_path=permanent_path,
            size_bytes=staged_size,
            storage_manager=storage_manager,
            token_collection=token_collection,
            cancellation_history=cancellation_history,
            cancellation_event_bus=cancellation_event_bus,
            cancellation_id=cancellation_id,
        )
        published = True
        return build_stored_direct_attachment_upload(
            file_id=file_id,
            permanent_path=permanent_path,
            display_name=display_name,
            declared_content_type=effective_content_type,
            size_bytes=staged_size,
            content_sha256=staged_sha256,
        )
    except asyncio.CancelledError:
        await cleanup_upload_artifacts(
            temp_path=staged_path, permanent_path=permanent_path if published else None
        )
        raise
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        await cleanup_upload_artifacts(
            temp_path=staged_path,
            permanent_path=(
                permanent_path
                if published
                or isinstance(
                    exception, MoveFileCommittedError | MoveFileCommittedAfterCancellationError
                )
                else None
            ),
        )
        raise coerce_to_soai_error(
            exception,
            operation=OPERATION_DIRECT_ATTACHMENT_UPLOAD_FAILURE,
        ) from exception
