"""SoAI - Shared document reading pipeline [backend/files/parsers/document_reading.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from core.concurrency.protocols import CancellationTokenProtocol
from core.di.validation import require_dependencies
from core.errors.exceptions import (
    PayloadTooLargeError,
    ProcessError,
    ServiceUnavailableError,
    SoAITimeoutError,
    ValidationError,
)
from core.files.content_types import normalize_content_type
from core.files.document_type_detection import (
    detect_mime_from_path,
    extract_extension,
)
from core.files.extraction_state import ExtractionState
from core.files.protocols import DocumentReaderProtocol, FileParserProtocol
from core.files.types import (
    DocumentReadResult,
    ParsedDocument,
    ParseExecutionContext,
)
from core.logging.protocols import StandardLogger
from core.logging.trace import get_logger
from files.parsers.document_ocr_types import DocumentOcrOutcome
from files.parsers.document_reading_pipeline_support import (
    ParseAttempt,
    normalize_metadata,
    try_parse_document,
)
from files.parsers.document_reading_validation import normalize_document_read_inputs
from files.parsers.document_text_slicing import slice_document_text

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.files.types import ParseProgressCallback
    from core.runtime.request_context import RequestContext
    from files.internal_protocols import DocumentOcrCoordinatorProtocol

__all__ = (
    "DocumentReadingPipeline",
    "DocumentReadingPipelineDependencies",
    "build_document_reading_pipeline",
)

LOGGER_NAME = "SoAI.files.parsers.document_reading"
OPERATION_DOCUMENT_READ_PARSE = "files.document_reading.parse"

_SLICE_SLACK_CHARS: int = 2000


@dataclass(frozen=True, slots=True)
class DocumentReadingPipelineDependencies:
    logger: StandardLogger
    ocr_coordinator: DocumentOcrCoordinatorProtocol
    pool: BoundedBlockingPool | None = None

    def __post_init__(self) -> None:
        require_dependencies(
            owner="DocumentReadingPipelineDependencies",
            logger=self.logger,
            ocr_coordinator=self.ocr_coordinator,
        )


class DocumentReadingPipeline(DocumentReaderProtocol):

    def __init__(self, deps: DocumentReadingPipelineDependencies) -> None:
        self._logger = deps.logger
        self._ocr_coordinator = deps.ocr_coordinator
        self._pool = deps.pool

    @override
    async def read_document_to_text(
        self,
        *,
        file_path: str,
        ocr_language: str,
        parser_registry: dict[str, FileParserProtocol],
        parse_timeout_sec: float,
        max_chars: int,
        offset_chars: int,
        display_name: str | None = None,
        request_context: RequestContext,
        cancellation_token: CancellationTokenProtocol | None = None,
        progress_callback: ParseProgressCallback | None = None,
    ) -> DocumentReadResult:
        normalized_inputs = normalize_document_read_inputs(
            file_path=file_path,
            parse_timeout_sec=parse_timeout_sec,
            max_chars=max_chars,
            offset_chars=offset_chars,
        )
        resolved_path = normalized_inputs.file_path
        timeout_sec = normalized_inputs.parse_timeout_sec
        max_chars_normalized = normalized_inputs.max_chars
        offset_chars_normalized = normalized_inputs.offset_chars
        start_time = time.monotonic()
        extraction_deadline = start_time + timeout_sec

        type_source = display_name or resolved_path
        extension = extract_extension(type_source)
        detected_mime = detect_mime_from_path(resolved_path)
        detected_type = detected_mime or (f"extension/{extension}" if extension else "unknown")

        parse_context = ParseExecutionContext(
            source_path=resolved_path,
            ocr_language=ocr_language,
            cancellation_token=cancellation_token,
            progress_callback=progress_callback,
            display_name=display_name,
            extraction_deadline=extraction_deadline,
            request_context=request_context,
            blocking_pool=self._pool,
        )
        extracted = await self.extract_document(
            context=parse_context,
            extension=extension,
            detected_mime=detected_mime,
            parser_registry=parser_registry,
            needed_chars=offset_chars_normalized + max_chars_normalized + _SLICE_SLACK_CHARS,
        )
        document = extracted.document
        return slice_document_text(
            content=document.content,
            parser_used=extracted.parser_used,
            detected_type=detected_type,
            page_count=document.page_count,
            metadata=document.metadata,
            warnings=document.warnings,
            max_chars=max_chars_normalized,
            offset_chars=offset_chars_normalized,
            extraction_state=document.extraction_state,
            missing_capabilities=document.missing_capabilities,
        )

    async def extract_document(
        self,
        *,
        context: ParseExecutionContext,
        extension: str,
        detected_mime: str,
        parser_registry: dict[str, FileParserProtocol],
        needed_chars: int,
        required_source_types: tuple[str, ...] = (),
    ) -> ParseAttempt:
        warnings: list[str] = []
        parsed = await try_parse_document(
            self._logger,
            extension=extension,
            detected_mime=detected_mime,
            parser_registry=parser_registry,
            timeout_sec=context.remaining_seconds(),
            warnings=warnings,
            operation=OPERATION_DOCUMENT_READ_PARSE,
            context=context,
            require_complete=bool(required_source_types),
        )
        parser_used = parsed.parser_used
        content = parsed.document.content
        page_count = parsed.document.page_count
        metadata = parsed.document.metadata
        extraction_state = parsed.document.extraction_state
        warnings.extend(parsed.document.warnings)
        if required_source_types:
            if extraction_state is not ExtractionState.COMPLETE:
                return parsed
            source_type = parsed.document.source_content_type
            if (
                source_type is None
                or normalize_content_type(source_type) not in required_source_types
            ):
                raise ValidationError("The document contents do not match the source format.")

        ocr_result = await self._ocr_coordinator.supplement(
            context=context,
            tika_document=parsed.document,
            extension=extension,
            needed_chars=needed_chars,
        )
        if required_source_types:
            if ocr_result.outcome is DocumentOcrOutcome.TIMED_OUT:
                raise SoAITimeoutError("Document OCR timed out.")
            if ocr_result.outcome is DocumentOcrOutcome.UNAVAILABLE:
                raise ServiceUnavailableError("Document OCR is unavailable.")
            if ocr_result.outcome is DocumentOcrOutcome.FAILED:
                raise ProcessError("Document OCR failed.")
        if ocr_result.supplements:
            supplement_text = "\n\n".join(ocr_result.supplements)
            if not content.strip():
                parser_used = "tesseract_ocr"
            content = (
                f"{content}\n\n{supplement_text}".strip() if content.strip() else supplement_text
            )
            metadata = dict(metadata) if isinstance(metadata, dict) else {}
            metadata["ocr_engine"] = "tesseract"
            warnings.append("Tesseract OCR supplemented raster-only document content.")
            if extraction_state in {ExtractionState.FAILED, ExtractionState.TIMED_OUT}:
                extraction_state = ExtractionState.DEGRADED
        if page_count is None and ocr_result.page_count is not None:
            page_count = ocr_result.page_count
        if ocr_result.outcome is DocumentOcrOutcome.TIMED_OUT:
            warnings.append("Document OCR timed out.")
            extraction_state = (
                ExtractionState.DEGRADED if content.strip() else ExtractionState.TIMED_OUT
            )
        elif ocr_result.outcome is DocumentOcrOutcome.UNSUPPORTED:
            warnings.append("Document OCR unsupported.")
            if extraction_state is not ExtractionState.UNSUPPORTED:
                extraction_state = (
                    ExtractionState.DEGRADED if content.strip() else ExtractionState.FAILED
                )
        elif ocr_result.outcome in {
            DocumentOcrOutcome.UNAVAILABLE,
            DocumentOcrOutcome.FAILED,
        }:
            warnings.append(f"Document OCR {ocr_result.outcome.value}.")
            extraction_state = (
                ExtractionState.DEGRADED if content.strip() else ExtractionState.FAILED
            )
        elif not ocr_result.complete:
            if required_source_types:
                raise PayloadTooLargeError("Document OCR exceeds the conversion output limit.")
            warnings.append("Document OCR stopped after satisfying the requested text slice.")
            extraction_state = ExtractionState.DEGRADED

        metadata_result = normalize_metadata(metadata)
        warnings.extend(metadata_result.warnings)
        return ParseAttempt(
            parser_used=parser_used or "unknown",
            document=ParsedDocument(
                content=content,
                page_count=page_count,
                metadata=metadata_result.metadata,
                warnings=tuple(warnings),
                extraction_state=extraction_state,
                missing_capabilities=parsed.document.missing_capabilities,
            ),
        )


def build_document_reading_pipeline(
    ocr_coordinator: DocumentOcrCoordinatorProtocol,
    *,
    pool: BoundedBlockingPool | None = None,
) -> DocumentReadingPipeline:
    logger = get_logger(LOGGER_NAME)
    return DocumentReadingPipeline(
        DocumentReadingPipelineDependencies(
            logger=logger,
            ocr_coordinator=ocr_coordinator,
            pool=pool,
        ),
    )
