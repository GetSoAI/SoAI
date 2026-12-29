"""SoAI - Bounded local document conversion [backend/files/parsers/document_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from functools import partial
from threading import Event
from typing import TYPE_CHECKING

from core.browser.html_pdf_renderer import HtmlPdfRenderRequest, render_html_file_to_pdf
from core.browser.pdf_document_merge import require_readable_pdf
from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.di.validation import require_dependencies
from core.errors.exceptions import SoAITimeoutError
from core.files.content_errors import (
    build_conversion_consent_error,
    build_conversion_validation_error,
)
from core.files.conversion_source import capture_conversion_source
from core.files.conversion_staging import (
    ConvertedFile,
    open_reserved_conversion_output,
    scoped_file_conversion,
)
from core.files.document_type_detection import extract_extension
from core.files.extraction_state import ExtractionState
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.files.types import ParseExecutionContext
from core.validation.strict_numbers import (
    require_non_negative_int_strict,
    require_positive_int_strict,
)
from core.web.html_markdown import convert_html_to_markdown
from files.parsers.document_conversion_formats import (
    HTML_DOCUMENT_EXTENSIONS,
    MARKDOWN_DOCUMENT_EXTENSIONS,
    document_source_content_types,
    document_target_content_type,
    is_office_document_reflow,
)
from files.parsers.document_markup import DOCUMENT_MARKUP_INPUT_BYTES, prepare_document_markup

if TYPE_CHECKING:
    from contextlib import AbstractAsyncContextManager

    from core.browser.playwright_session_resources import PlaywrightSessionResources
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import ConversionResources, ConversionStageWriter
    from core.files.protocols import FileParserProtocol
    from core.runtime.request_context import RequestContext
    from files.parsers.document_conversion_formats import DocumentTargetFormat
    from files.parsers.document_reading import DocumentReadingPipeline

__all__ = (
    "DocumentConversionLimits",
    "DocumentConversionResources",
    "convert_document",
)


@dataclass(frozen=True, slots=True)
class DocumentConversionLimits:
    input_bytes: int
    parser_response_bytes: int
    output_bytes: int

    def __post_init__(self) -> None:
        for limit in (self.input_bytes, self.parser_response_bytes, self.output_bytes):
            require_positive_int_strict(
                limit, error_message="Document conversion limits must be positive."
            )


@dataclass(frozen=True, slots=True)
class DocumentConversionResources:
    staging: ConversionResources
    document_reader: DocumentReadingPipeline
    parser_registry: dict[str, FileParserProtocol]
    playwright_sessions: PlaywrightSessionResources

    def __post_init__(self) -> None:
        require_dependencies(
            owner="DocumentConversionResources",
            staging=self.staging,
            document_reader=self.document_reader,
            parser_registry=self.parser_registry,
            playwright_sessions=self.playwright_sessions,
        )


def _stage_document(
    descriptor: int,
    *,
    directory: str,
    extension: str,
    limits: DocumentConversionLimits,
    resources: DocumentConversionResources,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> str:
    snapshot = capture_conversion_source(
        descriptor,
        directory,
        suffix=f".{extension}",
        maximum_bytes=limits.input_bytes,
        storage=resources.staging.storage,
        cancellation=cancellation,
        deadline=deadline,
        operation="document conversion",
        allow_empty=False,
    )
    return snapshot.content.file_path


async def _extract_document(
    context: ParseExecutionContext,
    extension: str,
    limits: DocumentConversionLimits,
    resources: DocumentConversionResources,
) -> str:
    parser = resources.parser_registry.get(extension)
    if parser is None:
        raise build_conversion_validation_error(
            "The document parser is unavailable for this source format."
        )
    if extension == "ipynb":
        document = await parser.parse(context)
    else:
        extracted = await resources.document_reader.extract_document(
            context=context,
            extension=extension,
            detected_mime="",
            parser_registry=resources.parser_registry,
            needed_chars=limits.output_bytes + 1,
            required_source_types=document_source_content_types(extension),
        )
        document = extracted.document
    if document.extraction_state is ExtractionState.TIMED_OUT:
        raise SoAITimeoutError("Document extraction timed out.")
    if document.extraction_state is not ExtractionState.COMPLETE:
        raise build_conversion_validation_error("The document could not be extracted completely.")
    return document.content


async def _write_text(
    text: str, output: ConversionStageWriter, deadline: MonotonicDeadline
) -> None:
    chunk_characters = STAGED_TRANSFER_CHUNK_SIZE // 4
    async with asyncio.timeout_at(deadline.deadline_monotonic):
        for start in range(0, len(text), chunk_characters):
            await output.write(text[start : start + chunk_characters].encode("utf-8"))


async def _convert_staged(
    extension: str,
    target_format: DocumentTargetFormat,
    *,
    context: ParseExecutionContext,
    limits: DocumentConversionLimits,
    deadline: MonotonicDeadline,
    resources: DocumentConversionResources,
    output: ConversionStageWriter,
) -> None:
    if not is_office_document_reflow(extension, target_format) and extension not in (
        HTML_DOCUMENT_EXTENSIONS | MARKDOWN_DOCUMENT_EXTENSIONS
    ):
        extracted = await _extract_document(context, extension, limits, resources)
        await _write_text(extracted, output, deadline)
        return
    html = await prepare_document_markup(
        context,
        extension,
        target_format,
        limits.input_bytes,
        resources.parser_registry.get(extension),
        resources.staging.pool,
        deadline,
    )
    if target_format == "html":
        await _write_text(html, output, deadline)
        return
    if target_format == "pdf":
        await render_html_file_to_pdf(
            HtmlPdfRenderRequest(
                html_path=context.source_path,
                stylesheet_path=None,
                asset_root=None,
                header_template="",
                footer_template="",
                timeout_sec=deadline.remaining_seconds(),
                self_contained_html=html,
            ),
            playwright_sessions=resources.playwright_sessions,
            output_sink=output.write,
            pool=resources.staging.pool,
        )
        return
    stopped = Event()
    markdown = await run_joined_thread_call(
        partial(
            convert_html_to_markdown,
            html,
            require_markup=True,
            maximum_bytes=limits.output_bytes,
            check_stopped=partial(
                check_cancellation_deadline, stopped, deadline, operation="html-markdown"
            ),
        ),
        task_name="document-render-markdown",
        on_cancel=stopped.set,
        pool=resources.staging.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    await _write_text(markdown, output, deadline)


async def _convert_document(
    descriptor: int,
    scratch: str,
    *,
    extension: str,
    target_format: DocumentTargetFormat,
    limits: DocumentConversionLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: DocumentConversionResources,
    request_context: RequestContext,
    ocr_language: str,
    content_type: str,
) -> ConvertedFile:
    path = await run_joined_thread_call(
        partial(
            _stage_document,
            descriptor,
            directory=scratch,
            extension=extension,
            limits=limits,
            resources=resources,
            deadline=deadline,
            cancellation=cancellation,
        ),
        task_name="document-stage-source",
        pool=resources.staging.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    context = ParseExecutionContext(
        source_path=path,
        display_name=None,
        ocr_language=ocr_language,
        cancellation_token=cancellation,
        progress_callback=None,
        extraction_deadline=deadline.deadline_monotonic,
        request_context=request_context,
        maximum_parser_response_bytes=limits.parser_response_bytes,
        blocking_pool=resources.staging.pool,
        maximum_output_bytes=limits.output_bytes,
        retain_source_on_cancellation=True,
    )
    output_suffix = ".md" if target_format == "markdown" else f".{target_format}"
    async with open_reserved_conversion_output(
        scratch,
        output_suffix,
        maximum_bytes=limits.output_bytes,
        storage=resources.staging.storage,
        pool=resources.staging.pool,
        deadline=deadline,
    ) as (output, output_path):
        await _convert_staged(
            extension,
            target_format,
            context=context,
            limits=limits,
            deadline=deadline,
            resources=resources,
            output=output,
        )
        await output.verify_size()
        size = output.size_bytes
    if target_format == "pdf":
        await run_joined_thread_call(
            partial(require_readable_pdf, output_path, deadline, stopped=cancellation.thread_event),
            task_name="document-verify-pdf",
            pool=resources.staging.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
    return ConvertedFile(
        output_path,
        size,
        content_type,
        metadata_changed=is_office_document_reflow(extension, target_format),
    )


def convert_document(
    source_descriptor: int,
    *,
    source_name: str,
    target_format: DocumentTargetFormat,
    limits: DocumentConversionLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: DocumentConversionResources,
    request_context: RequestContext,
    ocr_language: str = "eng",
    allow_metadata_loss: bool = False,
) -> AbstractAsyncContextManager[ConvertedFile]:
    descriptor = require_non_negative_int_strict(
        source_descriptor, error_message="Document conversion requires a readable descriptor."
    )
    extension = extract_extension(source_name)
    if extension in (HTML_DOCUMENT_EXTENSIONS | MARKDOWN_DOCUMENT_EXTENSIONS):
        limits = replace(limits, input_bytes=min(limits.input_bytes, DOCUMENT_MARKUP_INPUT_BYTES))
    elif is_office_document_reflow(extension, target_format):
        limits = replace(
            limits,
            parser_response_bytes=min(
                limits.parser_response_bytes, 4 * DOCUMENT_MARKUP_INPUT_BYTES
            ),
        )
    if is_office_document_reflow(extension, target_format) and not allow_metadata_loss:
        raise build_conversion_consent_error("Office reflow can omit original layout and media.")
    content_type = document_target_content_type(extension, target_format)
    return scoped_file_conversion(
        partial(
            _convert_document,
            descriptor,
            extension=extension,
            target_format=target_format,
            limits=limits,
            deadline=deadline,
            cancellation=cancellation,
            resources=resources,
            request_context=request_context,
            ocr_language=ocr_language,
            content_type=content_type,
        ),
        resources=resources.staging,
        deadline=deadline,
        cancellation=cancellation,
    )
