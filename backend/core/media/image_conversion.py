"""SoAI - Bounded static image conversion [backend/core/media/image_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from contextlib import ExitStack, contextmanager, nullcontext
from io import BytesIO
from typing import TYPE_CHECKING

from PIL import Image, ImageOps

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.content_errors import (
    build_conversion_consent_error,
    build_conversion_validation_error,
)
from core.files.content_snapshot import iter_snapshot_chunks
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.file_identity import FileIdentity
from core.files.image_inspection import open_inspected_image
from core.files.windows_handle_operations import reopen_windows_file_descriptor_for_reading
from core.media.image_bounded_encoding import encode_bounded_image
from core.media.image_container_chunks import read_png_color_chunks
from core.media.image_contracts import IMAGE_CONTENT_TYPES, ImageGeometry
from core.media.image_encoding import (
    EncodedImageConversion,
    ImageConversionFormatError,
    image_conversion_discards_metadata,
    prepare_image_encoding_pixels,
    read_image_exif,
    read_image_icc_profile,
    require_image_conversion_precision,
)
from core.media.image_lanczos_resampling import has_high_depth_grayscale, resample_image_lanczos
from core.platform.os import is_windows
from core.validation.strict_numbers import (
    require_finite_float_strict,
    require_non_negative_int_strict,
    require_positive_int_strict,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.image_inspection import InspectedImage
    from core.media.conversion_geometry import ConversionGeometry
    from core.media.image_encoding import ImageEncodedFormat

__all__ = (
    "convert_image",
    "encode_delivery_pixels",
    "open_image_encoding_pixels",
    "encode_image_reference",
)

_OPERATION = "image-conversion"
_LIMIT_MESSAGE = "The converted image exceeds the permitted output byte limit."


def _snapshot(
    descriptor: int,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> bytes:
    require_non_negative_int_strict(
        descriptor, error_message="Image input requires a valid file descriptor."
    )
    identity = FileIdentity.from_stat(os.fstat(descriptor))
    if not identity.is_regular_file:
        raise ValidationError("Image input requires a regular file.")
    if identity.size > maximum_bytes:
        raise PayloadTooLargeError("The image exceeds the permitted input byte limit.")
    with ExitStack() as resources:
        reading_descriptor = descriptor
        if is_windows():
            reading_descriptor = reopen_windows_file_descriptor_for_reading(descriptor)
            resources.callback(os.close, reading_descriptor)
            require_descriptor_snapshot_identity(reading_descriptor, identity)
        snapshot = resources.enter_context(BytesIO())
        for chunk in iter_snapshot_chunks(reading_descriptor, identity, cancellation, deadline):
            snapshot.write(chunk)
        require_descriptor_snapshot_identity(descriptor, identity)
        return snapshot.getvalue()


@contextmanager
def open_image_encoding_pixels(
    data: bytes,
    inspected: InspectedImage,
    content_type: ImageEncodedFormat,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    *,
    operation: str,
    resampling: bool,
) -> Generator[tuple[Image.Image, bytes, tuple[tuple[bytes, bytes], ...]]]:
    chunks = (
        read_png_color_chunks(
            data, cancellation=cancellation, deadline=deadline, operation=operation
        )
        if inspected.content_type == "image/png"
        else ()
    )
    with (
        ImageOps.exif_transpose(inspected.image)
        if inspected.orientation != 1
        else nullcontext(inspected.image)
    ) as oriented:
        with prepare_image_encoding_pixels(
            oriented,
            content_type,
            cancellation,
            deadline,
            resampling=resampling,
            png_color_chunks=chunks,
        ) as prepared:
            color_changed = read_image_icc_profile(prepared) != read_image_icc_profile(oriented)
            yield prepared, read_image_exif(oriented), () if color_changed else chunks


def encode_delivery_pixels(
    image: Image.Image,
    *,
    content_type: ImageEncodedFormat,
    icc_profile: bytes | None,
    exif: bytes,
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
    check_cancellation_deadline(cancellation.thread_event, deadline, operation=operation)
    with ExitStack() as resources:
        pixels = image
        profile = icc_profile
        has_alpha = "A" in pixels.getbands() or "transparency" in pixels.info
        if content_type == "image/jpeg" and has_alpha:
            alpha_source = resources.enter_context(pixels.convert("RGBA"))
            pixels = resources.enter_context(Image.new("RGB", image.size, "white"))
            alpha = resources.enter_context(alpha_source.getchannel("A"))
            pixels.paste(alpha_source, mask=alpha)
        elif (
            content_type == "image/webp"
            or (content_type == "image/jpeg" and pixels.mode not in {"RGB", "L", "CMYK"})
            or (content_type == "image/png" and pixels.mode == "CMYK")
        ):
            mode = "RGBA" if has_alpha else "RGB"
            if pixels.mode != mode:
                pixels = resources.enter_context(pixels.convert(mode))
        profile_mode = (
            b"GRAY"
            if has_high_depth_grayscale(pixels) or pixels.mode in {"1", "L", "LA"}
            else b"CMYK" if pixels.mode == "CMYK" else b"RGB "
        )
        try:
            return encode_bounded_image(
                pixels,
                content_type=content_type,
                exif=exif,
                icc_profile=(
                    profile
                    if profile and profile[36:40] == b"acsp" and profile[16:20] == profile_mode
                    else None
                ),
                maximum_bytes=maximum_bytes,
                cancellation=cancellation,
                deadline=deadline,
                operation=operation,
                limit_message=limit_message,
                png_color_chunks=png_color_chunks if content_type == "image/png" else (),
                preserve_transparent_rgb=preserve_transparent_rgb,
                delivery_quality=delivery_quality,
                jpeg_quality=jpeg_quality,
            )
        except (OSError, OverflowError, ValueError) as error:
            if isinstance(error, TimeoutError):
                raise
            raise ImageConversionFormatError(
                "The image cannot be encoded in the selected format."
            ) from error


def encode_image_reference(
    data: bytes,
    inspected: InspectedImage,
    target: ImageGeometry,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> bytes:
    operation = "image_input.prepare"
    resizing = (inspected.width, inspected.height) != (target.width, target.height)
    with open_image_encoding_pixels(
        data,
        inspected,
        "image/png",
        cancellation,
        deadline,
        operation=operation,
        resampling=resizing,
    ) as (prepared, _, chunks):
        with (
            resample_image_lanczos(
                prepared,
                target,
                has_alpha=inspected.has_alpha,
                cancellation=cancellation,
                deadline=deadline,
                operation=operation,
            )
            if resizing
            else nullcontext(prepared)
        ) as pixels:
            return encode_delivery_pixels(
                pixels,
                content_type="image/png",
                icc_profile=read_image_icc_profile(prepared),
                exif=b"",
                png_color_chunks=chunks,
                maximum_bytes=maximum_bytes,
                cancellation=cancellation,
                deadline=deadline,
                operation=operation,
                limit_message="The lossless image copy exceeds the permitted input byte limit.",
            )


def convert_image(
    source: bytes | int,
    *,
    content_type: ImageEncodedFormat,
    maximum_input_bytes: int,
    maximum_decoded_pixels: int,
    maximum_output_bytes: int,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resize: ConversionGeometry | None = None,
    quality: int | None = None,
    allow_metadata_loss: bool = True,
) -> EncodedImageConversion:
    if content_type not in IMAGE_CONTENT_TYPES:
        raise ValidationError("Image conversion supports JPEG, PNG, and WebP.")
    for limit in (maximum_input_bytes, maximum_decoded_pixels, maximum_output_bytes):
        require_positive_int_strict(
            limit, error_message="Image conversion limits must be positive."
        )
    require_finite_float_strict(
        deadline.deadline_monotonic, error_message="Image conversion requires a finite deadline."
    )
    check_cancellation_deadline(cancellation.thread_event, deadline, operation=_OPERATION)
    try:
        data = (
            source
            if isinstance(source, bytes)
            else _snapshot(source, maximum_input_bytes, cancellation, deadline)
        )
        with open_inspected_image(
            data,
            maximum_bytes=maximum_input_bytes,
            maximum_pixels=maximum_decoded_pixels,
            animation="reject",
            allowed_content_types=IMAGE_CONTENT_TYPES,
        ) as inspected:
            check_cancellation_deadline(cancellation.thread_event, deadline, operation=_OPERATION)
            original = ImageGeometry(inspected.width, inspected.height)
            geometry = resize.resolve(original, maximum_decoded_pixels, 1) if resize else original
            resizing = geometry != original
            if (
                inspected.content_type == content_type
                and inspected.orientation == 1
                and not (resizing or quality is not None)
            ):
                if len(data) > maximum_output_bytes:
                    raise PayloadTooLargeError(_LIMIT_MESSAGE)
                return EncodedImageConversion(data, False)
            metadata_changed = image_conversion_discards_metadata(
                data, inspected, content_type, cancellation, deadline
            )
            require_image_conversion_precision(
                data, inspected.image, inspected.content_type, content_type
            )
            with open_image_encoding_pixels(
                data,
                inspected,
                content_type,
                cancellation,
                deadline,
                operation=_OPERATION,
                resampling=resizing,
            ) as (prepared, exif, chunks):
                profile = read_image_icc_profile(prepared)
                metadata_changed |= profile != read_image_icc_profile(inspected.image) or (
                    profile is not None and profile[36:40] != b"acsp"
                )
                if metadata_changed and not allow_metadata_loss:
                    raise build_conversion_consent_error(
                        "Image conversion can omit transparency or ancillary image metadata."
                    )
                with (
                    resample_image_lanczos(
                        prepared,
                        geometry,
                        has_alpha=inspected.has_alpha,
                        cancellation=cancellation,
                        deadline=deadline,
                        operation=_OPERATION,
                        preserve_grayscale=True,
                        preserve_high_depth=True,
                    )
                    if resizing
                    else nullcontext(prepared)
                ) as pixels:
                    payload = encode_delivery_pixels(
                        pixels,
                        content_type=content_type,
                        icc_profile=profile,
                        exif=exif,
                        maximum_bytes=maximum_output_bytes,
                        cancellation=cancellation,
                        deadline=deadline,
                        operation=_OPERATION,
                        limit_message=_LIMIT_MESSAGE,
                        png_color_chunks=chunks,
                        preserve_transparent_rgb=True,
                        delivery_quality=quality,
                    )
                    return EncodedImageConversion(payload, metadata_changed)
    except (
        OSError,
        OverflowError,
        SyntaxError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        if isinstance(error, TimeoutError):
            raise
        raise build_conversion_validation_error(
            "The image could not be read or encoded safely."
        ) from error
