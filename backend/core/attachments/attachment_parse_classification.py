"""SoAI - WebUI attachment parse classification [backend/core/attachments/attachment_parse_classification.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.document_type_detection import extract_extension, is_image_type
from core.files.extraction_state import ExtractionState
from core.logging.trace import get_logger
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC

if TYPE_CHECKING:
    from core.attachments.attachment_descriptor_snapshot import AttachmentDescriptorSnapshot
    from core.files.protocols import (
        DocumentReaderProtocol,
        FileParserRegistryFactoryProtocol,
    )
    from core.files.types import DocumentReadResult
    from core.runtime.request_context import RequestContext

__all__ = (
    "ATTACHMENT_PARSE_CONTEXT_REASON",
    "AttachmentParseOutcome",
    "classify_attachment_snapshot_for_provider",
    "read_result_outcome",
)

LOGGER_NAME = "SoAI.core.attachments.attachment_parse_classification"
ATTACHMENT_PARSE_CONTEXT_REASON = "attachment_parse"
OPERATION_WEBUI_ATTACHMENT_PARSE_CLASSIFY = "webui.attachment_parse.classify"


@dataclass(frozen=True, slots=True)
class AttachmentParseOutcome:
    provider_mode: str | None
    provider_text: str | None
    provider_text_truncated: bool | None
    parse_state: str
    parse_error: str | None
    missing_capabilities: tuple[str, ...] = ()


def _parse_failure_outcome(*, image: bool) -> AttachmentParseOutcome:
    if image:
        return AttachmentParseOutcome(
            provider_mode="image",
            provider_text=None,
            provider_text_truncated=None,
            parse_state="ready",
            parse_error=None,
        )
    return AttachmentParseOutcome(
        provider_mode=None,
        provider_text=None,
        provider_text_truncated=None,
        parse_state="failed",
        parse_error="Attachment content parsing failed.",
    )


def read_result_outcome(*, image: bool, result: DocumentReadResult) -> AttachmentParseOutcome:
    content = str(result.content or "").strip()
    if result.extraction_state in {ExtractionState.FAILED, ExtractionState.TIMED_OUT}:
        return _parse_failure_outcome(image=image)
    if image:
        return AttachmentParseOutcome(
            provider_mode="image",
            provider_text=content or None,
            provider_text_truncated=(
                bool(result.truncated or result.extraction_state is ExtractionState.DEGRADED)
                if content
                else None
            ),
            parse_state="ready",
            parse_error=None,
            missing_capabilities=result.missing_capabilities,
        )
    if content:
        return AttachmentParseOutcome(
            provider_mode="text",
            provider_text=content,
            provider_text_truncated=bool(
                result.truncated or result.extraction_state is ExtractionState.DEGRADED,
            ),
            parse_state="ready",
            parse_error=None,
            missing_capabilities=result.missing_capabilities,
        )
    return AttachmentParseOutcome(
        provider_mode="reference",
        provider_text=None,
        provider_text_truncated=None,
        parse_state="ready",
        parse_error=None,
        missing_capabilities=result.missing_capabilities,
    )


async def classify_attachment_snapshot_for_provider(
    *,
    ocr_language: str,
    request_context: RequestContext,
    document_reader: DocumentReaderProtocol,
    parser_registry_factory: FileParserRegistryFactoryProtocol,
    snapshot: AttachmentDescriptorSnapshot,
    filename: str,
    mime_type: str,
    max_chars: int,
    parse_timeout_sec: float = float(INTERACTIVE_TIMEOUT_SEC),
    allow_image_input: bool = True,
) -> AttachmentParseOutcome:
    extension = extract_extension(filename)
    image = allow_image_input and is_image_type(mime_type, extension)
    try:
        result = await document_reader.read_document_to_text(
            ocr_language=ocr_language,
            request_context=request_context,
            parser_registry=parser_registry_factory(),
            file_path=snapshot.temp_path,
            offset_chars=0,
            parse_timeout_sec=parse_timeout_sec,
            max_chars=max_chars,
            display_name=filename,
        )
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Attachment content parsing failed during provider classification.",
            operation=OPERATION_WEBUI_ATTACHMENT_PARSE_CLASSIFY,
            level="warning",
        )
        return _parse_failure_outcome(image=image)
    return read_result_outcome(image=image, result=result)
