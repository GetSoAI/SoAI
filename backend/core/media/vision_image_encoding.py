"""SoAI - Clean bounded vision frame encoding [backend/core/media/vision_image_encoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from contextlib import ExitStack
from typing import TYPE_CHECKING

from PIL import Image

from core.errors.exceptions import PayloadTooLargeError
from core.files.image_inspection import open_inspected_image, read_png_sample_depth
from core.media.image_conversion import encode_delivery_pixels, open_image_encoding_pixels
from core.media.image_encoding import (
    ImageConversionFormatError,
    read_image_icc_profile,
    require_image_conversion_precision,
)
from core.media.image_lanczos_resampling import has_high_depth_grayscale, resample_image_lanczos
from core.media.vision_image_contracts import PreparedVisionFrame, vision_formats_for_transparency

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.image_inspection import InspectedImage
    from core.media.image_contracts import ImageGeometry
    from core.media.vision_image_contracts import VisionPreparationOptions

__all__ = ("encode_vision_frame",)


def encode_vision_frame(
    source: bytes,
    inspected: InspectedImage,
    target: ImageGeometry,
    options: VisionPreparationOptions,
    *,
    index: int,
    duration_ms: float | None,
    timestamp_ms: float | None,
    remaining_chars: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> PreparedVisionFrame:
    formats = vision_formats_for_transparency(
        options.formats, has_alpha=inspected.has_alpha and options.background is None
    )
    if not formats:
        raise ImageConversionFormatError(
            "Images with transparency require PNG or WebP, or an explicit white or black background before JPEG encoding."
        )
    precision = has_high_depth_grayscale(inspected.image) or (
        inspected.content_type == "image/png" and read_png_sample_depth(source) == 16
    )
    if precision and formats[0] == "image/webp" and "image/png" in formats:
        formats = tuple(sorted(formats, key=lambda content_type: content_type != "image/png"))
    failure: PayloadTooLargeError | ImageConversionFormatError | None = None
    for content_type in formats:
        try:
            require_image_conversion_precision(
                source, inspected.image, inspected.content_type, content_type
            )
            with ExitStack() as resources:
                transformations: list[str] = ["clean_encoded"]
                cropped_width = options.crop[2] if options.crop else inspected.width
                cropped_height = options.crop[3] if options.crop else inspected.height
                resizing = (cropped_width, cropped_height) != (target.width, target.height)
                pixels, _, chunks = resources.enter_context(
                    open_image_encoding_pixels(
                        source,
                        inspected,
                        content_type,
                        cancellation,
                        deadline,
                        operation="vision-image",
                        resampling=resizing,
                    )
                )
                if inspected.orientation != 1:
                    transformations.append("orientation_normalized")
                if options.crop is not None:
                    left, top, width, height = options.crop
                    pixels = resources.enter_context(
                        pixels.crop((left, top, left + width, top + height))
                    )
                    transformations.append("cropped")
                if resizing:
                    pixels = resources.enter_context(
                        resample_image_lanczos(
                            pixels,
                            target,
                            has_alpha=inspected.has_alpha,
                            cancellation=cancellation,
                            deadline=deadline,
                            operation="vision-image",
                            preserve_grayscale=True,
                            preserve_high_depth=True,
                        )
                    )
                    transformations.append(
                        "enlarged"
                        if target.width > cropped_width or target.height > cropped_height
                        else "fitted"
                    )
                profile = read_image_icc_profile(pixels)
                if profile != read_image_icc_profile(inspected.image):
                    transformations.append("color_normalized")
                has_alpha = "A" in pixels.getbands() or "transparency" in pixels.info
                if options.background is not None and has_alpha:
                    rgba = resources.enter_context(pixels.convert("RGBA"))
                    alpha = resources.enter_context(rgba.getchannel("A"))
                    pixels = resources.enter_context(
                        Image.new("RGB", rgba.size, options.background)
                    )
                    pixels.paste(rgba, mask=alpha)
                    has_alpha = False
                    transformations.append(f"composited_{options.background}")
                if content_type == "image/jpeg":
                    if has_alpha:
                        raise ImageConversionFormatError(
                            "JPEG vision encoding requires an explicit background for transparency."
                        )
                    transformations.append("jpeg_encoded")
                if precision and (resizing or content_type != "image/png"):
                    transformations.append("precision_normalized")
                data = encode_delivery_pixels(
                    pixels,
                    content_type=content_type,
                    exif=b"",
                    icc_profile=profile,
                    maximum_bytes=3 * (remaining_chars // 4),
                    cancellation=cancellation,
                    deadline=deadline,
                    operation="vision-image",
                    limit_message="The prepared image exceeds the encoded byte allowance.",
                    png_color_chunks=chunks,
                    preserve_transparent_rgb=True,
                    jpeg_quality=options.jpeg_quality if content_type == "image/jpeg" else None,
                )
                with open_inspected_image(
                    data,
                    maximum_bytes=3 * (remaining_chars // 4),
                    maximum_pixels=options.maximum_pixels,
                    animation="reject",
                ) as encoded:
                    has_alpha = encoded.has_alpha
                    if profile and read_image_icc_profile(encoded.image) != profile:
                        transformations.append("color_profile_removed")
                return PreparedVisionFrame(
                    index,
                    content_type,
                    data,
                    target,
                    hashlib.sha256(data).hexdigest(),
                    duration_ms,
                    timestamp_ms,
                    has_alpha,
                    tuple(transformations),
                )
        except (PayloadTooLargeError, ImageConversionFormatError) as exception:
            failure = exception
    if failure is None:
        raise ImageConversionFormatError("No permitted vision encoding is available.")
    raise failure
