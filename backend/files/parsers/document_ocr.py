"""SoAI - Central document OCR coordination [backend/files/parsers/document_ocr.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from threading import Event
from typing import TYPE_CHECKING

from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.di.validation import require_dependencies
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import (
    InsufficientDiskSpaceError,
    PayloadTooLargeError,
    SoAITimeoutError,
    StateError,
)
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.parse_execution import raise_if_parse_cancelled
from core.files.temp_directory_scope import scoped_temp_directory
from core.files.types import ParsedDocument, ParseExecutionContext
from core.media.cancellation import await_media_operation
from core.text.utf8_budget import Utf8OutputBudget
from core.validation.strict_numbers import require_int_in_range_strict
from files.parsers.document_ocr_rasters import (
    extract_ordered_document_rasters,
    supports_document_raster_extraction,
)
from files.parsers.document_ocr_types import (
    DocumentOcrOutcome,
    DocumentOcrResult,
    RasterCandidate,
)

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol
    from core.logging.protocols import StandardLogger
    from core.media.protocols import MediaOcrRuntimeProtocol

__all__ = ("DocumentOcrCoordinator", "DocumentOcrCoordinatorDependencies")

OPERATION_RASTER_EXTRACTION = "files.parsers.document_ocr.raster_extraction"
OPERATION_TESSERACT = "files.parsers.document_ocr.tesseract"


@dataclass(frozen=True, slots=True)
class DocumentOcrCoordinatorDependencies:
    ocr_runtime: MediaOcrRuntimeProtocol
    logger: StandardLogger
    storage: DiskSpaceReservationProviderProtocol | None = None
    pdf_ocr_dpi: int = 300

    def __post_init__(self) -> None:
        require_int_in_range_strict(
            self.pdf_ocr_dpi,
            minimum=36,
            maximum=300,
            error_message="PDF OCR DPI must be between 36 and 300.",
        )
        require_dependencies(
            owner="DocumentOcrCoordinatorDependencies",
            logger=self.logger,
            ocr_runtime=self.ocr_runtime,
            pdf_ocr_dpi=self.pdf_ocr_dpi,
        )


class DocumentOcrCoordinator:
    def __init__(self, deps: DocumentOcrCoordinatorDependencies) -> None:
        self._ocr_runtime = deps.ocr_runtime
        self._logger = deps.logger
        self._storage = deps.storage
        self._pdf_ocr_dpi = deps.pdf_ocr_dpi

    async def supplement(
        self,
        *,
        context: ParseExecutionContext,
        tika_document: ParsedDocument,
        extension: str,
        needed_chars: int,
    ) -> DocumentOcrResult:
        if not supports_document_raster_extraction(extension):
            outcome = (
                DocumentOcrOutcome.SUCCEEDED
                if tika_document.content.strip()
                else DocumentOcrOutcome.UNSUPPORTED
            )
            return DocumentOcrResult(outcome=outcome)
        raise_if_parse_cancelled(context)
        try:
            async with scoped_temp_directory(
                directory=None,
                prefix="soai-document-ocr-",
                operation_label="document-ocr",
                pool=context.blocking_pool,
                deadline=MonotonicDeadline(context.extraction_deadline),
            ) as scratch_directory:
                stopped = Event()
                candidates, page_count = await await_media_operation(
                    run_joined_thread_call(
                        partial(
                            extract_ordered_document_rasters,
                            storage=self._storage,
                            pdf_ocr_dpi=self._pdf_ocr_dpi,
                        ),
                        context.source_path,
                        extension,
                        scratch_directory,
                        context.extraction_deadline,
                        stopped,
                        task_name="document-ocr-raster-extraction",
                        pool=context.blocking_pool,
                        admission_deadline=MonotonicDeadline(context.extraction_deadline),
                        retain_resources_until_complete=True,
                        preserve_cancellation_requests=True,
                        on_cancel=stopped.set,
                    ),
                    context.cancellation_token,
                    extraction_deadline=context.extraction_deadline,
                )
                if not candidates:
                    outcome = (
                        DocumentOcrOutcome.SUCCEEDED
                        if tika_document.content.strip()
                        else DocumentOcrOutcome.UNSUPPORTED
                    )
                    return DocumentOcrResult(outcome=outcome, page_count=page_count)
                return await self._ocr_candidates(
                    context=context,
                    tika_content=tika_document.content,
                    candidates=candidates,
                    page_count=page_count,
                    needed_chars=needed_chars,
                )
        except TaskCancelledError:
            raise
        except (SoAITimeoutError, TimeoutError):
            return DocumentOcrResult(outcome=DocumentOcrOutcome.TIMED_OUT, complete=False)
        except FileNotFoundError:
            return DocumentOcrResult(outcome=DocumentOcrOutcome.UNAVAILABLE, complete=False)
        except (PayloadTooLargeError, InsufficientDiskSpaceError):
            if context.maximum_output_bytes is not None:
                raise
            return DocumentOcrResult(outcome=DocumentOcrOutcome.FAILED, complete=False)
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            log_handled_exception(
                self._logger,
                exception,
                message="Document OCR raster extraction failed.",
                operation=OPERATION_RASTER_EXTRACTION,
                level="warning",
            )
            return DocumentOcrResult(outcome=DocumentOcrOutcome.FAILED, complete=False)

    async def _ocr_candidates(
        self,
        *,
        context: ParseExecutionContext,
        tika_content: str,
        candidates: tuple[RasterCandidate, ...],
        page_count: int | None,
        needed_chars: int,
    ) -> DocumentOcrResult:
        normalized_tika_content = _normalize_text(tika_content)
        normalized_seen: set[str] = {normalized_tika_content} if normalized_tika_content else set()
        supplements: list[str] = []
        total_chars = 0
        output_budget = Utf8OutputBudget(
            context.maximum_output_bytes, "Document OCR exceeds the conversion output limit."
        )
        output_budget.add(tika_content.strip())
        for candidate in candidates:
            raise_if_parse_cancelled(context)
            remaining_seconds = context.remaining_seconds()
            if remaining_seconds <= 0:
                return DocumentOcrResult(
                    outcome=DocumentOcrOutcome.TIMED_OUT,
                    supplements=tuple(supplements),
                    page_count=page_count,
                    complete=False,
                )
            try:
                text = await await_media_operation(
                    self._ocr_runtime.read_text(
                        candidate.path,
                        context.ocr_language,
                        deadline=MonotonicDeadline(context.extraction_deadline),
                        document_raster=True,
                    ),
                    context.cancellation_token,
                    extraction_deadline=context.extraction_deadline,
                )
            except TaskCancelledError:
                raise
            except (FileNotFoundError, StateError):
                return DocumentOcrResult(
                    outcome=DocumentOcrOutcome.UNAVAILABLE,
                    supplements=tuple(supplements),
                    page_count=page_count,
                    complete=False,
                )
            except (SoAITimeoutError, TimeoutError):
                return DocumentOcrResult(
                    outcome=DocumentOcrOutcome.TIMED_OUT,
                    supplements=tuple(supplements),
                    page_count=page_count,
                    complete=False,
                )
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                log_handled_exception(
                    self._logger,
                    exception,
                    message="Document OCR execution failed.",
                    operation=OPERATION_TESSERACT,
                    level="warning",
                )
                return DocumentOcrResult(
                    outcome=DocumentOcrOutcome.FAILED,
                    supplements=tuple(supplements),
                    page_count=page_count,
                    complete=False,
                )
            text = _retain_novel_ocr_lines(
                text,
                normalized_tika_content=normalized_tika_content,
                normalized_seen=normalized_seen,
            )
            normalized = _normalize_text(text)
            if normalized and normalized not in normalized_seen:
                supplement = f"--- {candidate.label} ---\n{text.strip()}"
                output_budget.add(supplement, separator_bytes=2 if output_budget.used_bytes else 0)
                supplements.append(supplement)
                normalized_seen.add(normalized)
                total_chars += len(supplement)
            if total_chars >= needed_chars:
                return DocumentOcrResult(
                    outcome=DocumentOcrOutcome.SUCCEEDED,
                    supplements=tuple(supplements),
                    page_count=page_count,
                    complete=False,
                )
        if not supplements and not tika_content.strip():
            return DocumentOcrResult(
                outcome=DocumentOcrOutcome.FAILED,
                page_count=page_count,
                complete=False,
            )
        return DocumentOcrResult(
            outcome=DocumentOcrOutcome.SUCCEEDED,
            supplements=tuple(supplements),
            page_count=page_count,
        )


def _normalize_text(value: str) -> str:
    return " ".join(value.casefold().split())


def _retain_novel_ocr_lines(
    value: str,
    *,
    normalized_tika_content: str,
    normalized_seen: set[str],
) -> str:
    normalized_value = _normalize_text(value)
    if not normalized_value:
        return ""
    if normalized_value in normalized_tika_content:
        return ""
    if any(normalized_value in previous for previous in normalized_seen):
        return ""
    novel_lines: list[str] = []
    retained_lines: set[str] = set()
    for line in value.splitlines():
        normalized_line = _normalize_text(line)
        if not normalized_line:
            continue
        if normalized_line in retained_lines:
            continue
        if normalized_line in normalized_tika_content:
            continue
        if any(normalized_line in previous for previous in normalized_seen):
            continue
        novel_lines.append(line.strip())
        retained_lines.add(normalized_line)
    return "\n".join(novel_lines)
