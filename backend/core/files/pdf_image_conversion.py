"""SoAI - Bounded PDF page raster conversion [backend/core/files/pdf_image_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from pypdfium2 import PdfDocument, PdfiumError
from pypdfium2.raw import FORMTYPE_ACRO_FORM, FORMTYPE_NONE, FPDF_FORMFILLINFO

from core.files.content_errors import build_conversion_validation_error
from core.files.conversion_source import convert_staged_descriptor
from core.files.pdf_raster_geometry import validate_pdf_raster_scale
from core.files.pdfium_access import exclusive_pdfium_access
from core.media.image_bounded_encoding import encode_bounded_image
from core.validation.strict_numbers import require_int_in_range_strict, require_positive_int_strict

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractAsyncContextManager

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import (
        ConversionResources,
        ConversionStageWriter,
        ConvertedFile,
    )
    from core.media.image_encoding import ImageEncodedFormat

__all__ = ("PdfImageConversion", "PdfImageLimits", "convert_pdf_to_image")


@dataclass(frozen=True, slots=True)
class PdfImageLimits:
    input_bytes: int
    output_bytes: int
    maximum_pixels: int


@dataclass(frozen=True, slots=True)
class PdfImageConversion:
    content_type: ImageEncodedFormat
    page_number: int | None = None
    dpi: int = 144

    def __post_init__(self) -> None:
        if self.page_number is not None:
            require_positive_int_strict(
                self.page_number, error_message="PDF page must be positive."
            )
        require_int_in_range_strict(
            self.dpi, minimum=36, maximum=300, error_message="PDF DPI must be between 36 and 300."
        )


def _render_pdf_page(
    source: str,
    output: ConversionStageWriter,
    _output_path: str,
    checkpoint: Callable[[], None],
    *,
    options: PdfImageConversion,
    limits: PdfImageLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> bool:
    try:
        with (
            exclusive_pdfium_access(
                timeout_seconds=deadline.remaining_seconds(), check_cancelled=checkpoint
            ),
            PdfDocument(source) as document,
        ):
            checkpoint()
            form_type = document.get_formtype()
            if form_type == FORMTYPE_ACRO_FORM:
                document.init_forms(FPDF_FORMFILLINFO(version=2, xfa_disabled=True))
            elif form_type != FORMTYPE_NONE:
                raise build_conversion_validation_error(
                    "The PDF uses a form type that cannot be rendered safely."
                )
            pages = len(document)
            if options.page_number is None and pages != 1:
                raise build_conversion_validation_error(
                    "Set pdf_page for a PDF with multiple pages.", field="pdf_page"
                )
            page_number = options.page_number or 1
            if not 1 <= page_number <= pages:
                raise build_conversion_validation_error(
                    "The PDF page number is outside the document.", field="pdf_page"
                )
            with closing(document.get_page(page_number - 1)) as page:
                width, height = page.get_size()
                scale = validate_pdf_raster_scale(
                    width, height, dpi=options.dpi, maximum_pixels=limits.maximum_pixels
                )
                with closing(page.render(scale=scale)) as bitmap, bitmap.to_pil() as image:
                    encoded = encode_bounded_image(
                        image,
                        content_type=options.content_type,
                        exif=b"",
                        icc_profile=None,
                        maximum_bytes=limits.output_bytes,
                        cancellation=cancellation,
                        deadline=deadline,
                        operation="PDF page conversion",
                        limit_message="The rendered PDF page exceeds the output byte limit.",
                    )
    except PdfiumError as error:
        raise build_conversion_validation_error(
            "The PDF cannot be opened or rendered safely."
        ) from error
    checkpoint()
    output.write_from_worker(encoded)
    return True


def convert_pdf_to_image(
    descriptor: int,
    *,
    options: PdfImageConversion,
    limits: PdfImageLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
) -> AbstractAsyncContextManager[ConvertedFile]:
    suffix = f".{options.content_type.removeprefix('image/')}"
    return convert_staged_descriptor(
        descriptor,
        (suffix, options.content_type),
        "PDF page conversion",
        partial(
            _render_pdf_page,
            options=options,
            limits=limits,
            deadline=deadline,
            cancellation=cancellation,
        ),
        limits=limits,
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
    )
