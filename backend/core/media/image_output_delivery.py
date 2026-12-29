"""SoAI - Lanczos delivery of produced images at their accepted output size [backend/core/media/image_output_delivery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import PayloadTooLargeError, StateError
from core.files.image_inspection import open_inspected_image
from core.media.image_contracts import ImageGeometry
from core.media.image_conversion import (
    encode_delivery_pixels,
    open_image_encoding_pixels,
)
from core.media.image_delivery_geometry import built_in_upscale_bound
from core.media.image_encoding import (
    has_multichannel_16_bit_png,
    read_image_icc_profile,
    require_image_conversion_precision,
)
from core.media.image_gaussian_noise import (
    ImageNoiseFormatError,
    apply_image_gaussian_noise,
)
from core.media.image_lanczos_resampling import (
    resample_image_lanczos,
)
from core.media.image_runtime_result import ImageProducedOutput

if TYPE_CHECKING:
    from PIL.Image import Image

    from core.media.image_contracts import ImageDeliveryFraming, ImageOutputConstraint
    from core.media.image_encoding import ImageEncodedFormat
    from core.media.protocols import ImageResampler

__all__ = (
    "deliver_image_output",
    "image_delivery_byte_limit",
    "resample_encoded_image",
)

_OPERATION = "image_output.deliver"


def _encoded_format(content_type: str) -> ImageEncodedFormat:
    if content_type == "image/png":
        return "image/png"
    if content_type == "image/jpeg":
        return "image/jpeg"
    if content_type == "image/webp":
        return "image/webp"
    raise StateError("The produced image format cannot be resized for delivery.")


def resample_encoded_image(
    output: ImageProducedOutput,
    target: ImageGeometry,
    resampler: ImageResampler | None,
    *,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
    limit_message: str,
    noise_percent: int = 0,
    delivery_format: ImageEncodedFormat | None = None,
    delivery_quality: int | None = None,
    lossless_intermediate: bool = False,
) -> ImageProducedOutput:
    content_type = _encoded_format(output.content_type)
    target_format = delivery_format or content_type
    check_cancellation_deadline(cancellation.thread_event, deadline, operation=operation)
    with open_inspected_image(
        output.image_bytes,
        maximum_bytes=len(output.image_bytes),
        maximum_pixels=output.geometry.width * output.geometry.height,
        animation="reject",
        allowed_content_types=frozenset({content_type}),
    ) as inspected:
        if (
            lossless_intermediate
            and content_type == "image/jpeg"
            and inspected.image.mode in {"RGB", "L"}
        ):
            target_format = "image/png"
            delivery_quality = 2
        if (inspected.width, inspected.height) != (output.geometry.width, output.geometry.height):
            raise StateError("The produced image differs from its decoded geometry.")
        if noise_percent and has_multichannel_16_bit_png(output.image_bytes, content_type):
            raise ImageNoiseFormatError("Noisy delivery cannot preserve 16-bit PNG color samples.")
        require_image_conversion_precision(
            output.image_bytes, inspected.image, content_type, target_format
        )
        with open_image_encoding_pixels(
            output.image_bytes,
            inspected,
            target_format,
            cancellation,
            deadline,
            operation=operation,
            resampling=resampler is not None,
        ) as (prepared, exif, chunks):
            with _noise_source(prepared) if noise_percent else nullcontext(prepared) as source:
                with (
                    resampler(
                        source,
                        target,
                        has_alpha=inspected.has_alpha and content_type != "image/jpeg",
                        cancellation=cancellation,
                        deadline=deadline,
                        operation=operation,
                    )
                    if resampler is not None
                    else nullcontext(source)
                ) as pixels:
                    if noise_percent:
                        apply_image_gaussian_noise(
                            pixels,
                            noise_percent,
                            output.sha256_hex,
                            cancellation,
                            deadline,
                            operation,
                        )
                    data = encode_delivery_pixels(
                        pixels,
                        content_type=target_format,
                        icc_profile=read_image_icc_profile(prepared),
                        exif=exif,
                        maximum_bytes=maximum_bytes,
                        cancellation=cancellation,
                        deadline=deadline,
                        operation=operation,
                        limit_message=limit_message,
                        png_color_chunks=chunks,
                        delivery_quality=delivery_quality,
                        preserve_transparent_rgb=bool(noise_percent)
                        or target_format != content_type,
                    )
    return replace(
        output,
        image_bytes=data,
        content_type=target_format,
        geometry=target,
        sha256_hex=hashlib.sha256(data).hexdigest(),
    )


def _noise_source(
    image: Image,
) -> AbstractContextManager[Image]:
    color_key = image.info.get("transparency")
    if image.mode in {"LA", "RGBA", "CMYK", "I;16"} or (
        image.mode in {"RGB", "L"} and color_key is None
    ):
        return nullcontext(image)
    if image.mode in ("1", "L") and color_key is not None:
        return image.convert("LA")
    if color_key is not None or "A" in image.getbands():
        return image.convert("RGBA")
    return image.convert("L" if image.mode == "1" else "RGB")


def deliver_image_output(
    output: ImageProducedOutput,
    delivery: ImageGeometry,
    *,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    framing: ImageDeliveryFraming | None = None,
    noise_percent: int = 0,
    source_box: tuple[int, int, int, int] | None = None,
    delivery_format: ImageEncodedFormat | None = None,
    delivery_quality: int | None = None,
) -> ImageProducedOutput:
    check_cancellation_deadline(cancellation.thread_event, deadline, operation=_OPERATION)
    resizing = source_box is not None or delivery != output.geometry
    if (
        not resizing
        and not noise_percent
        and delivery_quality is None
        and delivery_format in (None, output.content_type)
    ):
        if len(output.image_bytes) > maximum_bytes:
            raise PayloadTooLargeError(
                "The delivered image exceeds the permitted output byte limit."
            )
        return output
    content = _content_geometry(output.geometry, source_box)
    bound = built_in_upscale_bound(content)
    if delivery.width > bound.width or delivery.height > bound.height:
        raise StateError("Image delivery exceeds the built-in Lanczos upscale bound.")
    try:
        return resample_encoded_image(
            output,
            delivery,
            (
                partial(
                    resample_image_lanczos,
                    framing=framing,
                    source_box=source_box,
                    preserve_grayscale=bool(noise_percent),
                    preserve_high_depth=(delivery_format or output.content_type) == "image/png",
                )
                if resizing
                else None
            ),
            maximum_bytes=maximum_bytes,
            cancellation=cancellation,
            deadline=deadline,
            operation=_OPERATION,
            limit_message="The delivered image exceeds the permitted output byte limit.",
            noise_percent=noise_percent,
            delivery_format=delivery_format,
            delivery_quality=delivery_quality,
        )
    except PayloadTooLargeError as exception:
        exception.public_message = "The resized image exceeds the size limit. Request a smaller output size or fewer images."
        raise


def _content_geometry(
    canvas: ImageGeometry, source_box: tuple[int, int, int, int] | None
) -> ImageGeometry:
    if source_box is None:
        return canvas
    left, top, right, bottom = source_box
    if not (0 <= left < right <= canvas.width and 0 <= top < bottom <= canvas.height):
        raise StateError("Image delivery crop is outside the verified output.")
    return ImageGeometry(right - left, bottom - top)


def image_delivery_byte_limit(
    produced: ImageGeometry,
    delivery: ImageGeometry,
    outputs: ImageOutputConstraint,
    core_maximum_bytes: int,
    spent_bytes: int,
    *,
    source_box: tuple[int, int, int, int] | None = None,
) -> int:
    produced = _content_geometry(produced, source_box)
    core_bytes = core_maximum_bytes - spent_bytes
    if delivery.width * delivery.height > produced.width * produced.height:
        return core_bytes
    return min(outputs.maximum_bytes, outputs.maximum_total_bytes - spent_bytes, core_bytes)
