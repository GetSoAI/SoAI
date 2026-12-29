"""SoAI - Canonical direct attachment parsing [backend/features/chat/direct_attachment_parsing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.attachments.attachment_descriptor_snapshot import (
    close_attachment_descriptor_snapshot,
    load_physical_attachment_snapshot,
)
from core.attachments.attachment_event_payloads import conversation_attachment_changed_event
from core.attachments.attachment_parse_classification import (
    ATTACHMENT_PARSE_CONTEXT_REASON,
    classify_attachment_snapshot_for_provider,
)
from core.attachments.attachment_parse_failure import mark_attachment_parse_failed
from core.attachments.attachment_parse_persistence import persist_attachment_parse_outcome
from core.attachments.physical_attachment_files import load_soai_file_record
from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.di.validation import require_dependencies
from core.errors.exception_logging import log_exception
from core.errors.exceptions import InsufficientDiskSpaceError
from core.errors.external_service_exception import ExternalServiceError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.managed_storage_errors import FileStorageSecurityError
from core.files.storage_root_resolution import resolve_managed_files_storage_root
from core.logging.trace import get_logger
from core.media.config import resolve_media_parse_timeout
from core.runtime.request_context import create_system_context
from core.timing.epoch import epoch_ms
from core.users.ocr_preferences import resolve_user_ocr_language
from core.validation.strict_numbers import require_non_negative_int_strict
from features.api.runtime.webui_attachments.provider_text_settings import (
    read_provider_text_settings,
)

if TYPE_CHECKING:
    from typing import Literal

    from core.attachments.protocols_database import DatabaseConversationAttachmentsProtocol
    from core.config.protocols import ConfigProtocol
    from core.events.protocols import EventBusProtocol
    from core.files.protocols import (
        DatabaseFilesProtocol,
        DocumentReaderProtocol,
        FileParserRegistryFactoryProtocol,
        FilesPathResolverProtocol,
    )
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol
    from core.types.json import JSONDict
    from core.users.protocols_database import DatabaseUsersProtocol

    type DirectAttachmentParseStatus = Literal["parsed", "failed", "stale"]

__all__ = (
    "DirectAttachmentParseDependencies",
    "DirectAttachmentParseResult",
    "parse_direct_attachment",
)

LOGGER_NAME = "SoAI.features.chat.direct_attachment_parsing"
OPERATION = "chat.direct_attachment.parse"
DIRECT_ATTACHMENT_PARSE_EXCEPTIONS: tuple[type[Exception], ...] = (
    *HANDLED_RUNTIME_EXCEPTIONS,
    FileStorageSecurityError,
)


@dataclass(frozen=True, slots=True)
class DirectAttachmentParseDependencies:
    config: ConfigProtocol
    files: FilesPathResolverProtocol
    database_users: DatabaseUsersProtocol
    database_files: DatabaseFilesProtocol
    database_attachments: DatabaseConversationAttachmentsProtocol
    document_reader: DocumentReaderProtocol
    parser_registry_factory: FileParserRegistryFactoryProtocol
    event_bus: EventBusProtocol
    file_content_pool: BoundedBlockingPool
    storage_manager: DiskSpaceReservationProviderProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="DirectAttachmentParseDependencies",
            config=self.config,
            files=self.files,
            database_users=self.database_users,
            database_files=self.database_files,
            database_attachments=self.database_attachments,
            document_reader=self.document_reader,
            parser_registry_factory=self.parser_registry_factory,
            event_bus=self.event_bus,
            file_content_pool=self.file_content_pool,
            storage_manager=self.storage_manager,
        )


@dataclass(frozen=True, slots=True)
class DirectAttachmentParseResult:
    status: DirectAttachmentParseStatus
    attachment: JSONDict | None


def _require_attachment_string(attachment: JSONDict, field_name: str) -> str:
    value = attachment.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise FileStorageSecurityError("Attachment metadata is invalid.")
    return value


async def _publish_attachment(
    deps: DirectAttachmentParseDependencies,
    attachment: JSONDict | None,
) -> None:
    if attachment is not None:
        await deps.event_bus.publish(conversation_attachment_changed_event(attachment))


async def parse_direct_attachment(
    *,
    deps: DirectAttachmentParseDependencies,
    attachment: JSONDict,
) -> DirectAttachmentParseResult:
    conv_id = _require_attachment_string(attachment, "conv_id")
    attachment_id = _require_attachment_string(attachment, "attachment_id")
    user_id = require_non_negative_int_strict(
        attachment.get("user_id"),
        error_message="Attachment user_id is invalid.",
    )
    try:
        ocr_language = await resolve_user_ocr_language(deps.database_users, user_id)
        settings = read_provider_text_settings(deps.config)
        filename = _require_attachment_string(attachment, "filename")
        mime_type = _require_attachment_string(attachment, "mime_type")
        record = await load_soai_file_record(
            deps.database_files, user_id=user_id, attachment=attachment
        )
        if record is None:
            raise FileStorageSecurityError("Attachment file catalog row is missing.")
        snapshot = await load_physical_attachment_snapshot(
            resolve_managed_files_storage_root(deps.config, deps.files),
            file_content_pool=deps.file_content_pool,
            storage_manager=deps.storage_manager,
            record=record,
            attachment=attachment,
        )
        if snapshot is None:
            raise FileStorageSecurityError("Attachment content could not be verified for parsing.")
        try:
            outcome = await classify_attachment_snapshot_for_provider(
                ocr_language=ocr_language,
                request_context=create_system_context(
                    ATTACHMENT_PARSE_CONTEXT_REASON,
                    user_id=user_id,
                ),
                document_reader=deps.document_reader,
                parser_registry_factory=deps.parser_registry_factory,
                snapshot=snapshot,
                filename=filename,
                mime_type=mime_type,
                max_chars=settings.max_store_chars,
                allow_image_input=attachment.get("vision_input_allowed") is not False,
                parse_timeout_sec=resolve_media_parse_timeout(
                    deps.config,
                    filename=filename,
                    mime_type=mime_type,
                    default_timeout_seconds=settings.upload_parse_timeout_sec,
                ),
            )
        finally:
            close_attachment_descriptor_snapshot(snapshot)
        updated = await persist_attachment_parse_outcome(
            deps.database_attachments,
            conv_id=conv_id,
            user_id=user_id,
            attachment_id=attachment_id,
            outcome=outcome,
            now_ms=epoch_ms(),
        )
        await _publish_attachment(deps, updated)
        return DirectAttachmentParseResult(
            status="parsed" if updated is not None else "stale",
            attachment=updated,
        )
    except (ExternalServiceError, InsufficientDiskSpaceError, TimeoutError):
        raise
    except DIRECT_ATTACHMENT_PARSE_EXCEPTIONS as exception:
        log_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Direct attachment parsing failed.",
            operation=OPERATION,
            details={"attachment_id": attachment_id},
        )
        failed = await mark_attachment_parse_failed(
            deps.database_attachments,
            conv_id=conv_id,
            user_id=user_id,
            attachment_id=attachment_id,
            parse_error="Attachment parsing failed.",
        )
        await _publish_attachment(deps, failed)
        return DirectAttachmentParseResult(
            status="failed" if failed is not None else "stale",
            attachment=failed,
        )
