"""SoAI - Image parsing with EXIF extraction and OCR [backend/files/parsers/media/image_parser.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, override

from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.deadlines import MonotonicDeadline
from core.di.validation import require_dependencies
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import ProcessError, SoAITimeoutError, StateError
from core.files.extraction_state import ExtractionState
from core.files.parse_execution import raise_if_parse_cancelled
from core.files.types import ParsedDocument, ParseExecutionContext
from core.imports.availability import module_available
from core.media.cancellation import await_media_operation
from core.media.image_exif_metadata import apply_exif_metadata
from files.parsers.media_parser import BaseMediaParser

if TYPE_CHECKING:
    from collections.abc import Callable

    from PIL.Image import Image

    from core.logging.protocols import StandardLogger
    from core.media.protocols import MediaOcrRuntimeProtocol
    from core.types.json import JSONDict

heif_registrar: Callable[[], None] | None
if module_available("pi_heif"):
    from pi_heif import register_heif_opener

    heif_registrar = register_heif_opener
else:
    heif_registrar = None

__all__ = ("ImageParser", "ImageParserDependencies")

OPERATION_TESSERACT_OCR = "file_parsers.tesseract_ocr"
OPERATION_EXTRACT_EXIF = "file_parsers.extract_exif"


@dataclass(frozen=True, slots=True)
class ImageParserDependencies:
    ocr_runtime: MediaOcrRuntimeProtocol
    heif_supported: bool
    logger: StandardLogger

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ImageParserDependencies",
            ocr_runtime=self.ocr_runtime,
            heif_supported=self.heif_supported,
            logger=self.logger,
        )


class ImageParser(BaseMediaParser):
    def __init__(self, deps: ImageParserDependencies) -> None:
        super().__init__()
        self._ocr_runtime = deps.ocr_runtime
        self._logger = deps.logger
        if deps.heif_supported and heif_registrar is not None:
            heif_registrar()

    @override
    async def parse(self, context: ParseExecutionContext) -> ParsedDocument:
        raise_if_parse_cancelled(context)
        metadata: JSONDict = {}
        try:
            text = await await_media_operation(
                self._ocr_runtime.read_text(
                    context.source_path,
                    context.ocr_language,
                    deadline=MonotonicDeadline(context.extraction_deadline),
                    inspect_image=partial(self._record_metadata, context.source_path, metadata),
                ),
                context.cancellation_token,
                extraction_deadline=context.extraction_deadline,
            )
        except TaskCancelledError:
            raise
        except (SoAITimeoutError, OSError, ProcessError, StateError) as exception:
            log_handled_exception(
                self._logger,
                exception,
                message="Tesseract OCR did not complete for image.",
                operation=OPERATION_TESSERACT_OCR,
                level="debug",
            )
            return ParsedDocument(
                content="",
                metadata=metadata,
                extraction_state=(
                    ExtractionState.TIMED_OUT
                    if isinstance(exception, SoAITimeoutError | TimeoutError)
                    else ExtractionState.FAILED
                ),
                warnings=("Image OCR did not complete.",),
            )
        raise_if_parse_cancelled(context)
        if text:
            metadata["ocr_engine"] = "tesseract"
        return ParsedDocument(content=text, metadata=metadata)

    def _record_metadata(self, source_path: str, metadata: JSONDict, image: Image) -> None:
        source_metadata, _ = self._init_media_context(source_path)
        metadata.update(source_metadata)
        metadata.update({"width": image.width, "height": image.height, "format": image.format})
        if image.mode:
            metadata["mode"] = image.mode
        try:
            apply_exif_metadata(metadata, image)
        except (OSError, ValueError) as exception:
            log_handled_exception(
                self._logger,
                exception,
                message="Image EXIF metadata could not be read.",
                operation=OPERATION_EXTRACT_EXIF,
                level="debug",
            )
