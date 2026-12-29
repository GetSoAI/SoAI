"""SoAI - Source-agnostic direct attachment ingestion [backend/features/chat/direct_attachment_ingestion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.attachments.direct_upload_metadata import (
    ensure_existing_direct_upload_matches,
    matches_released_upload_filename,
    normalize_direct_upload_declared_size,
    normalize_direct_upload_mime_type,
    require_direct_upload_client_id,
    resolve_direct_upload_display_name,
)
from core.attachments.direct_upload_persistence import StoredDirectAttachmentUpload
from core.attachments.direct_upload_storage import (
    store_direct_attachment_upload,
    store_staged_direct_attachment_upload,
)
from core.concurrency.cancellation_cleanup import (
    run_idempotent_current_task_operation,
    wait_for_task_completion,
)
from core.config.upload_limits import UploadLimitType, resolve_upload_limit_bytes
from core.database.operation_status import DatabaseOperationStatusValue
from core.database.protocols import DatabaseOperationStatusProtocol
from core.database.write_acceptance import completed_write_outcome
from core.di.validation import require_dependencies
from core.errors.exceptions import ConflictError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.storage_root_resolution import resolve_managed_files_storage_root
from core.files.upload_cleanup import cleanup_upload_artifacts

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.attachments.protocols_database import DatabaseConversationAttachmentsProtocol
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.config.protocols import ConfigProtocol
    from core.files.protocols import FilesPathResolverProtocol
    from core.hardware.protocols_storage import StorageManagerProtocol
    from core.tasks.protocols import (
        CancellationEventBusProtocol,
        CancellationHistoryProtocol,
        TokenCollectionProtocol,
    )
    from core.types.json import JSONDict

__all__ = (
    "DirectAttachmentIngestionDependencies",
    "DirectAttachmentIngestionResult",
    "ingest_direct_attachment",
    "ingest_staged_direct_attachment",
)


@dataclass(frozen=True, slots=True)
class DirectAttachmentIngestionDependencies:
    config: ConfigProtocol
    files: FilesPathResolverProtocol
    database_attachments: DatabaseConversationAttachmentsProtocol
    database_operation_status: DatabaseOperationStatusProtocol
    storage_manager: StorageManagerProtocol
    file_content_pool: BoundedBlockingPool
    token_collection: TokenCollectionProtocol
    cancellation_history: CancellationHistoryProtocol
    cancellation_event_bus: CancellationEventBusProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="DirectAttachmentIngestionDependencies",
            config=self.config,
            files=self.files,
            database_attachments=self.database_attachments,
            database_operation_status=self.database_operation_status,
            storage_manager=self.storage_manager,
            file_content_pool=self.file_content_pool,
            token_collection=self.token_collection,
            cancellation_history=self.cancellation_history,
            cancellation_event_bus=self.cancellation_event_bus,
        )


@dataclass(frozen=True, slots=True)
class DirectAttachmentIngestionResult:
    attachment: JSONDict
    created: bool


async def _persist_direct_attachment(
    *,
    deps: DirectAttachmentIngestionDependencies,
    stored: StoredDirectAttachmentUpload,
    conv_id: str,
    user_id: int,
    normalized_client_id: str,
    upload_origin: str = "direct",
    vision_input_allowed: bool = True,
    upload_deadline_monotonic_ms: int | None = None,
) -> DirectAttachmentIngestionResult:
    write_task = asyncio.create_task(
        deps.database_attachments.stage_physical_attachment(
            conv_id=conv_id,
            user_id=user_id,
            file_id=stored.file_id,
            file_path=stored.file_path,
            filename=stored.filename,
            mime_type=stored.mime_type,
            size_bytes=stored.size_bytes,
            content_sha256=stored.content_sha256,
            preview_type=stored.preview_type,
            client_attachment_id=normalized_client_id,
            created_at_ms=stored.created_at_ms,
            expires_at_ms=stored.expires_at_ms,
            upload_origin=upload_origin,
            vision_input_allowed=vision_input_allowed,
            upload_deadline_monotonic_ms=upload_deadline_monotonic_ms,
        ),
        name="features.chat.direct_attachment_ingestion.accept",
    )

    async def _resolve_failure() -> None:
        await wait_for_task_completion(write_task, retain_resources_until_complete=True)
        outcome = await completed_write_outcome(write_task, deps.database_operation_status)
        if outcome in {
            DatabaseOperationStatusValue.FAILED,
            DatabaseOperationStatusValue.SKIPPED,
            DatabaseOperationStatusValue.NOT_COMMITTED,
        }:
            existing = await deps.database_attachments.get_attachment_by_client_id(
                conv_id=conv_id,
                user_id=user_id,
                client_attachment_id=normalized_client_id,
            )
            if existing is None or existing.get("file_path") != stored.file_path:
                await cleanup_upload_artifacts(temp_path=None, permanent_path=stored.file_path)
        elif not write_task.cancelled() and write_task.exception() is None:
            accepted = write_task.result()
            if accepted.get("file_id") != stored.file_id:
                await cleanup_upload_artifacts(temp_path=None, permanent_path=stored.file_path)

    try:
        staged = await asyncio.shield(write_task)
    except asyncio.CancelledError:
        await run_idempotent_current_task_operation(
            _resolve_failure, restore_cancellation_requests=False
        )
        raise
    except HANDLED_RUNTIME_EXCEPTIONS:
        await run_idempotent_current_task_operation(
            _resolve_failure, restore_cancellation_requests=False
        )
        raise
    created = staged.get("file_id") == stored.file_id
    if not created:
        await cleanup_upload_artifacts(temp_path=None, permanent_path=stored.file_path)
    return DirectAttachmentIngestionResult(attachment=staged, created=created)


async def ingest_direct_attachment(
    *,
    deps: DirectAttachmentIngestionDependencies,
    read_chunk: Callable[[int], Awaitable[bytes]],
    declared_size: int | None,
    declared_content_type: str | None,
    display_name: str,
    source_filename: str | None,
    conv_id: str,
    user_id: int,
    client_attachment_id: str,
    cancellation_id: str,
) -> DirectAttachmentIngestionResult:
    normalized_client_id = require_direct_upload_client_id(client_attachment_id)
    filename = resolve_direct_upload_display_name(display_name, source_filename)
    mime_type = normalize_direct_upload_mime_type(declared_content_type)
    normalized_size = normalize_direct_upload_declared_size(declared_size)
    existing = await deps.database_attachments.get_attachment_by_client_id(
        conv_id=conv_id,
        user_id=user_id,
        client_attachment_id=normalized_client_id,
    )
    if existing is not None:
        try:
            ensure_existing_direct_upload_matches(
                existing,
                filename=filename,
                mime_type=mime_type,
                size_bytes=normalized_size,
            )
        except ConflictError:
            existing_name = existing.get("filename")
            matching_legacy_name = (
                existing.get("upload_origin") is None
                and isinstance(existing_name, str)
                and matches_released_upload_filename(existing_name, filename)
            )
            if existing.get("size_bytes") != normalized_size or (
                existing_name != filename and not matching_legacy_name
            ):
                raise
            existing = None
        if existing is not None:
            return DirectAttachmentIngestionResult(attachment=existing, created=False)
    stored = await store_direct_attachment_upload(
        read_chunk=read_chunk,
        declared_size=normalized_size,
        declared_content_type=declared_content_type,
        display_name=filename,
        storage_root=resolve_managed_files_storage_root(deps.config, deps.files),
        max_bytes=resolve_upload_limit_bytes(deps.config, UploadLimitType.FILE),
        storage_manager=deps.storage_manager,
        token_collection=deps.token_collection,
        cancellation_history=deps.cancellation_history,
        cancellation_event_bus=deps.cancellation_event_bus,
        cancellation_id=cancellation_id,
        file_content_pool=deps.file_content_pool,
    )
    return await _persist_direct_attachment(
        deps=deps,
        stored=stored,
        conv_id=conv_id,
        user_id=user_id,
        normalized_client_id=normalized_client_id,
    )


async def ingest_staged_direct_attachment(
    *,
    deps: DirectAttachmentIngestionDependencies,
    staged_path: str,
    staged_size: int,
    staged_sha256: str,
    declared_content_type: str | None,
    display_name: str,
    source_filename: str | None,
    conv_id: str,
    user_id: int,
    client_attachment_id: str,
    cancellation_id: str,
    upload_origin: str = "direct",
    vision_input_allowed: bool = True,
    upload_deadline_monotonic_ms: int | None = None,
) -> DirectAttachmentIngestionResult:
    normalized_client_id = require_direct_upload_client_id(client_attachment_id)
    filename = resolve_direct_upload_display_name(display_name, source_filename)
    stored = await store_staged_direct_attachment_upload(
        staged_path=staged_path,
        staged_size=staged_size,
        staged_sha256=staged_sha256,
        declared_content_type=declared_content_type,
        display_name=filename,
        storage_root=resolve_managed_files_storage_root(deps.config, deps.files),
        max_bytes=resolve_upload_limit_bytes(deps.config, UploadLimitType.FILE),
        storage_manager=deps.storage_manager,
        token_collection=deps.token_collection,
        cancellation_history=deps.cancellation_history,
        cancellation_event_bus=deps.cancellation_event_bus,
        cancellation_id=cancellation_id,
        file_content_pool=deps.file_content_pool,
    )
    return await _persist_direct_attachment(
        deps=deps,
        stored=stored,
        conv_id=conv_id,
        user_id=user_id,
        normalized_client_id=normalized_client_id,
        upload_origin=upload_origin,
        vision_input_allowed=vision_input_allowed,
        upload_deadline_monotonic_ms=upload_deadline_monotonic_ms,
    )
