"""SoAI - Managed physical attachment file authority [backend/core/attachments/physical_attachment_files.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.attachments.attachment_constants import WEBUI_CHAT_ATTACHMENT_PURPOSE
from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ValidationError
from core.files.content_blocks import verify_content_blocks
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import verify_descriptor_content
from core.files.managed_file_opening import ManagedFileDescriptor, open_managed_file_descriptor
from core.files.managed_storage_errors import FileStorageSecurityError
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.validation.integers import is_non_negative_strict_int, is_strict_int

if TYPE_CHECKING:
    from core.attachments.protocols_database import DatabaseConversationAttachmentsProtocol
    from core.concurrency.deadlines import MonotonicDeadline
    from core.files.content_blocks import FileContentVerificationCache, VerifiedContentBlocks
    from core.files.database_types import FileCatalogRecordWithPath
    from core.files.protocols import DatabaseFilesProtocol
    from core.types.json import JSONDict

__all__ = (
    "VerifiedPhysicalAttachmentFile",
    "load_soai_file_attachment",
    "load_soai_file_record",
    "open_authorized_soai_file_descriptor",
    "open_verified_soai_file_descriptor",
)


@dataclass(frozen=True, slots=True)
class VerifiedPhysicalAttachmentFile(ManagedFileDescriptor):
    verified_blocks: VerifiedContentBlocks | None = None


def _metadata_field_matches(part: JSONDict, attachment: JSONDict, field_name: str) -> bool:
    part_value = part.get(field_name)
    attachment_value = attachment.get(field_name)
    return type(part_value) is type(attachment_value) and part_value == attachment_value


def _require_catalog_record_authority(
    record: FileCatalogRecordWithPath,
    *,
    file_id: str,
    user_id: int,
) -> None:
    if record.get("id") != file_id:
        raise ValidationError("SoAI file catalog record identity is invalid.")
    if not is_strict_int(record.get("user_id")) or record.get("user_id") != user_id:
        raise ValidationError("SoAI file catalog record owner is invalid.")
    if record.get("purpose") != WEBUI_CHAT_ATTACHMENT_PURPOSE:
        raise ValidationError("Attachment file purpose is invalid.")
    if "api_key_id" not in record or record.get("api_key_id") is not None:
        raise ValidationError("Attachment file ownership is invalid.")
    if (
        not is_non_negative_strict_int(record.get("size_bytes"))
        or not isinstance(record.get("content_sha256"), str)
        or not is_canonical_sha256_hexdigest(record["content_sha256"])
        or not isinstance(record.get("file_path"), str)
        or not record["file_path"]
    ):
        raise ValidationError("SoAI file catalog record authority is invalid.")


async def load_soai_file_attachment(
    database_attachments: DatabaseConversationAttachmentsProtocol,
    *,
    conv_id: str,
    user_id: int,
    part: JSONDict,
) -> JSONDict | None:
    attachment_id = part.get("attachment_id")
    if not isinstance(attachment_id, str) or not attachment_id:
        raise ValidationError("SoAI file attachment_id is required.")
    attachment = await database_attachments.get_attachment(
        conv_id=conv_id,
        user_id=user_id,
        attachment_id=attachment_id,
    )
    if attachment is None:
        return None
    if (
        attachment.get("attachment_id") != attachment_id
        or attachment.get("conv_id") != conv_id
        or not is_strict_int(attachment.get("user_id"))
        or attachment.get("user_id") != user_id
        or attachment.get("file_id") != part.get("file_id")
    ):
        raise ValidationError("SoAI file attachment repository returned invalid identity.")
    for field_name in (
        "file_id",
        "filename",
        "mime_type",
        "size_bytes",
        "preview_type",
        "created_at_ms",
    ):
        if not _metadata_field_matches(part, attachment, field_name):
            return None
    part_revision = part.get("attachment_revision")
    attachment_revision = attachment.get("attachment_revision")
    if not is_strict_int(part_revision):
        raise ValidationError("SoAI file attachment metadata changed before provider projection.")
    if not is_strict_int(attachment_revision):
        return None
    if part_revision == attachment_revision:
        return attachment
    return None


async def load_soai_file_record(
    database_files: DatabaseFilesProtocol,
    *,
    user_id: int,
    attachment: JSONDict,
) -> FileCatalogRecordWithPath | None:
    attachment_user_id = attachment.get("user_id")
    if not is_strict_int(attachment_user_id) or attachment_user_id != user_id:
        raise ValidationError("SoAI file owner is invalid.")
    file_id = attachment.get("file_id")
    if not isinstance(file_id, str) or not file_id:
        raise ValidationError("SoAI file catalog id is missing.")
    record = await database_files.get_file_info_with_path(
        file_id,
        enforce_owner=True,
        user_id=user_id,
        api_key_id=None,
    )
    if record is None:
        return None
    _require_catalog_record_authority(record, file_id=file_id, user_id=user_id)
    return record


def _close_managed_file_descriptor(managed: ManagedFileDescriptor) -> None:
    os.close(managed.descriptor)


async def open_authorized_soai_file_descriptor(
    storage_root: str,
    record: FileCatalogRecordWithPath,
    attachment: JSONDict,
    *,
    file_content_pool: BoundedBlockingPool,
    deadline: MonotonicDeadline | None = None,
) -> ManagedFileDescriptor:
    file_id = attachment.get("file_id")
    owner_user_id = attachment.get("user_id")
    if not isinstance(file_id, str) or not file_id:
        raise ValidationError("SoAI file catalog id is missing.")
    if not is_strict_int(owner_user_id):
        raise ValidationError("SoAI file owner is invalid.")
    _require_catalog_record_authority(
        record,
        file_id=file_id,
        user_id=owner_user_id,
    )
    managed = await run_joined_thread_call(
        open_managed_file_descriptor,
        storage_root,
        record["file_path"],
        task_name="webui-attachment-file-open",
        pool=file_content_pool,
        admission_deadline=deadline or deadline_after(float(INTERACTIVE_TIMEOUT_SEC)),
        retain_resources_until_complete=True,
        cancelled_result_cleanup=_close_managed_file_descriptor,
    )
    if managed.size_bytes != record["size_bytes"] or managed.size_bytes != attachment.get(
        "size_bytes"
    ):
        os.close(managed.descriptor)
        raise FileStorageSecurityError("SoAI file size changed.")
    return managed


async def open_verified_soai_file_descriptor(
    storage_root: str,
    *,
    file_content_pool: BoundedBlockingPool,
    record: FileCatalogRecordWithPath,
    attachment: JSONDict,
    verification_cache: FileContentVerificationCache | None = None,
    reuse_verified_blocks: bool = False,
) -> VerifiedPhysicalAttachmentFile:
    deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    managed = await open_authorized_soai_file_descriptor(
        storage_root, record, attachment, file_content_pool=file_content_pool, deadline=deadline
    )
    completed = False
    try:
        blocks = (
            verification_cache.get(record["content_sha256"])
            if verification_cache is not None and reuse_verified_blocks
            else None
        )
        if blocks is not None and blocks.size_bytes != managed.size_bytes:
            raise FileStorageSecurityError("Verified attachment size differs from its catalog.")
        try:
            if verification_cache is None:
                await verify_descriptor_content(
                    managed.descriptor,
                    expected_size=managed.size_bytes,
                    expected_sha256=record["content_sha256"],
                    pool=file_content_pool,
                    deadline=deadline,
                )
            elif blocks is None:
                blocks = await verify_content_blocks(
                    managed.descriptor,
                    expected_size=managed.size_bytes,
                    expected_sha256=record["content_sha256"],
                    pool=file_content_pool,
                    deadline=deadline,
                )
                verification_cache.put(record["content_sha256"], blocks)
        except (ValidationError, FileContentChangedError) as exception:
            raise FileStorageSecurityError(
                "SoAI file content could not be verified."
            ) from exception
        completed = True
        return VerifiedPhysicalAttachmentFile(managed.descriptor, managed.size_bytes, blocks)
    finally:
        if not completed:
            os.close(managed.descriptor)
