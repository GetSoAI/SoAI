"""SoAI - Bounded image container encoding [backend/core/media/image_bounded_encoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
from collections.abc import Buffer
from typing import TYPE_CHECKING, override

from PIL.PngImagePlugin import PngInfo

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.validation.strict_numbers import require_int_in_range_strict

if TYPE_CHECKING:
    from PIL.Image import Image

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.image_encoding import ImageEncodedFormat

__all__ = ("encode_bounded_image",)

_JPEG_QUALITY = 95


class _BoundedImageBuffer(io.BytesIO):
    def __init__(
        self,
        maximum_bytes: int,
        cancellation: CancellationTokenProtocol | None,
        deadline: MonotonicDeadline | None,
        operation: str,
        limit_message: str,
    ) -> None:
        super().__init__()
        self._maximum_bytes = maximum_bytes
        self._cancellation = cancellation
        self._deadline = deadline
        self._operation = operation
        self._limit_message = limit_message
        self.size = 0

    @override
    def write(self, buffer: Buffer, /) -> int:
        check_cancellation_deadline(
            self._cancellation.thread_event if self._cancellation is not None else None,
            self._deadline,
            operation=self._operation,
        )
        with memoryview(buffer) as view:
            self.size += view.nbytes
            if self.size > self._maximum_bytes:
                raise PayloadTooLargeError(self._limit_message)
        return super().write(buffer)


def encode_bounded_image(
    image: Image,
    *,
    content_type: ImageEncodedFormat,
    exif: bytes,
    icc_profile: bytes | None,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
    limit_message: str,
    png_color_chunks: tuple[tuple[bytes, bytes], ...] = (),
    preserve_transparent_rgb: bool = False,
    delivery_quality: int | None = None,
    jpeg_quality: int | None = None,
) -> bytes:
    if jpeg_quality is not None:
        if content_type != "image/jpeg" or delivery_quality is not None:
            raise ValidationError(
                "Exact JPEG quality requires JPEG output and no delivery quality."
            )
        require_int_in_range_strict(
            jpeg_quality,
            minimum=40,
            maximum=95,
            error_message="Exact JPEG quality must be an integer from 40 to 95.",
        )
    with _BoundedImageBuffer(
        maximum_bytes, cancellation, deadline, operation, limit_message
    ) as encoded:
        if content_type == "image/png":
            metadata = PngInfo() if png_color_chunks else None
            if metadata is not None:
                for chunk, data in png_color_chunks:
                    metadata.add(chunk, data)
            image.save(
                encoded,
                format="PNG",
                exif=exif,
                icc_profile=icc_profile,
                pnginfo=metadata,
                compress_level=-1 if delivery_quality is None else delivery_quality - 1,
            )
        elif content_type == "image/jpeg":
            if image.mode not in {"RGB", "L", "CMYK"}:
                raise ValidationError("JPEG images require opaque RGB, grayscale, or CMYK samples.")
            image.save(
                encoded,
                format="JPEG",
                subsampling=0,
                quality=(
                    jpeg_quality
                    if jpeg_quality is not None
                    else _JPEG_QUALITY if delivery_quality is None else delivery_quality * 10
                ),
                exif=exif,
                icc_profile=icc_profile,
            )
        elif content_type == "image/webp":
            image.save(
                encoded,
                format="WEBP",
                exif=exif,
                icc_profile=icc_profile,
                lossless=delivery_quality is None,
                quality=80 if delivery_quality is None else delivery_quality * 10,
                exact=preserve_transparent_rgb,
            )
        else:
            raise ValidationError("The image format cannot be encoded.")
        check_cancellation_deadline(cancellation.thread_event, deadline, operation=operation)
        return encoded.getvalue()
