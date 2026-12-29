"""SoAI - Deterministic image input and binary-alpha mask preparation [backend/core/media/image_input_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from functools import partial
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import PayloadTooLargeError, SoAIError, ValidationError
from core.files.image_inspection import (
    open_inspected_image,
    read_png_sample_depth,
    read_webp_canvas_size,
    require_image_content_type,
)
from core.files.image_signature import validate_image_signature
from core.media.image_bounded_encoding import encode_bounded_image
from core.media.image_contracts import IMAGE_CONTENT_TYPES, ImageGeometry, ImageSourcePreparation
from core.media.image_conversion import encode_image_reference
from core.media.image_encoding import (
    read_image_icc_profile,
)
from core.media.image_request_errors import (
    build_image_input_limit_error,
    build_image_request_validation_error,
)
from core.media.image_source_constraints import resolve_image_execution_geometry
from core.validation.strict_numbers import require_positive_int_strict

__all__ = (
    "ImageDecodeRequiresIsolation",
    "ImageMaskTarget",
    "ImagePreparationLimits",
    "PreparedImageInput",
    "prepare_image_input",
)


class ImageDecodeRequiresIsolation(SoAIError):
    code: str | int = "image_decode_requires_isolation"


@dataclass(frozen=True, slots=True)
class PreparedImageInput:
    content_type: str
    source_geometry: ImageGeometry
    execution_geometry: ImageGeometry
    orientation: int
    has_alpha: bool
    execution_bytes: bytes | None
    execution_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class ImagePreparationLimits:
    maximum_source_bytes: int
    maximum_source_pixels: int
    maximum_execution_bytes: int
    maximum_execution_pixels: int
    preparation: ImageSourcePreparation
    maximum_execution_geometry: ImageGeometry | None = None
    allow_upscale_padding: bool = False

    def __post_init__(self) -> None:
        for limit in (
            self.maximum_source_bytes,
            self.maximum_source_pixels,
            self.maximum_execution_bytes,
            self.maximum_execution_pixels,
        ):
            require_positive_int_strict(limit, error_message="Image limits must be positive.")


@dataclass(frozen=True, slots=True)
class ImageMaskTarget:
    source_geometry: ImageGeometry
    execution_geometry: ImageGeometry


def _encode_png(
    image: Image.Image,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> bytes:
    return encode_bounded_image(
        image,
        content_type="image/png",
        exif=b"",
        icc_profile=read_image_icc_profile(image),
        maximum_bytes=maximum_bytes,
        cancellation=cancellation,
        deadline=deadline,
        operation="image_input.encode",
        limit_message="The lossless image copy exceeds the permitted input byte limit.",
    )


def _prepare_mask(
    image: Image.Image,
    target: ImageGeometry,
    *,
    normalize: bool,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> bytes | None:
    with nullcontext(image) if image.mode == "RGBA" else image.convert("RGBA") as rgba:
        with rgba.getchannel("A") as alpha:
            histogram = alpha.histogram()
        if any(histogram[1:255]):
            raise build_image_request_validation_error(
                "Mask alpha must be 0 for pixels to change or 255 for pixels to preserve.",
                param="mask",
            )
        if histogram[0] == 0:
            raise build_image_request_validation_error(
                "The mask selects no pixels to change. Select at least one pixel.", param="mask"
            )
        if rgba.size == (target.width, target.height):
            if normalize or image.mode != "RGBA":
                return _encode_png(rgba, maximum_bytes, cancellation, deadline)
            return None
        with rgba.resize((target.width, target.height), Image.Resampling.NEAREST) as resized:
            with resized.getchannel("A") as alpha:
                if alpha.histogram()[0] == 0:
                    raise build_image_request_validation_error(
                        "The mask selection disappears when the image is fitted to the model. Select a larger area to change.",
                        param="mask",
                    )
            return _encode_png(resized, maximum_bytes, cancellation, deadline)


def prepare_image_input(
    image_bytes: bytes,
    *,
    role: Literal["reference", "mask"],
    limits: ImagePreparationLimits,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    mask_target: ImageMaskTarget | None = None,
    allowed_content_types: frozenset[str] = IMAGE_CONTENT_TYPES,
    maximum_inline_source_pixels: int | None = None,
) -> PreparedImageInput:
    if role not in {"reference", "mask"}:
        raise ValidationError("Image input role is invalid.")
    if (role == "mask") != (mask_target is not None):
        raise build_image_request_validation_error(
            "The mask requires the accepted dimensions of reference zero.", param="mask"
        )
    param = "mask" if role == "mask" else "image"
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image_input.inspect"
    )
    if len(image_bytes) > limits.maximum_source_bytes:
        raise build_image_input_limit_error(
            "The image exceeds the permitted encoded byte limit. Select a smaller file.",
            param=param,
            details={"limit_type": "source_bytes", "maximum_bytes": limits.maximum_source_bytes},
        )
    inline_fit_limit = maximum_inline_source_pixels if limits.preparation.policy == "fit" else None
    maximum_decode_pixels = (
        min(limits.maximum_source_pixels, inline_fit_limit)
        if inline_fit_limit is not None
        else limits.maximum_source_pixels
    )
    can_isolate = maximum_decode_pixels < limits.maximum_source_pixels
    if role == "mask":
        allowed_content_types = frozenset({"image/png"})
    inspecting = True
    try:
        if inline_fit_limit is not None:
            prefix = image_bytes[:32]
            content_type = validate_image_signature(prefix)[1]
            if content_type == "image/webp":
                require_image_content_type(content_type, allowed_content_types)
                canvas = read_webp_canvas_size(prefix)
                if canvas is None or canvas[0] * canvas[1] > maximum_decode_pixels:
                    raise ImageDecodeRequiresIsolation("WebP requires isolated image decoding.")
        if maximum_decode_pixels == 0:
            raise ImageDecodeRequiresIsolation("The source requires isolated image decoding.")
        with open_inspected_image(
            image_bytes,
            maximum_bytes=limits.maximum_source_bytes,
            maximum_pixels=maximum_decode_pixels,
            animation="reject",
            allowed_content_types=allowed_content_types,
        ) as inspected:
            inspecting = False
            check_cancellation_deadline(
                cancellation.thread_event, deadline, operation="image_input.inspect"
            )
            source = ImageGeometry(inspected.width, inspected.height)
            if inspected.content_type is None:
                raise ValidationError("The image content type could not be verified.")
            if mask_target is not None:
                sample_depth = read_png_sample_depth(image_bytes)
                if sample_depth is None or sample_depth > 8:
                    raise build_image_request_validation_error(
                        "This mask has unsupported sample precision. Export it as an 8-bit RGBA PNG.",
                        param="mask",
                    )
                if not inspected.has_alpha:
                    raise build_image_request_validation_error(
                        "The PNG mask must contain an alpha channel that marks the pixels to change.",
                        param="mask",
                    )
                if source != mask_target.source_geometry:
                    expected = mask_target.source_geometry
                    raise build_image_request_validation_error(
                        f"The mask is {source.width}x{source.height}, but reference zero is {expected.width}x{expected.height}. Export the mask at the reference size.",
                        param="mask",
                    )
                execution = mask_target.execution_geometry
            else:
                execution = resolve_image_execution_geometry(
                    source,
                    limits.preparation,
                    maximum_pixels=limits.maximum_execution_pixels,
                    param=param,
                    maximum_geometry=limits.maximum_execution_geometry,
                    allow_upscale_padding=limits.allow_upscale_padding,
                    checkpoint=partial(
                        check_cancellation_deadline,
                        cancellation.thread_event,
                        deadline,
                        operation="image_input.inspect",
                    ),
                )
            execution_bytes: bytes | None = None
            if role == "mask" or inspected.orientation != 1 or execution != source:
                if role == "mask" and inspected.orientation != 1:
                    ImageOps.exif_transpose(inspected.image, in_place=True)
                execution_bytes = (
                    _prepare_mask(
                        inspected.image,
                        execution,
                        normalize=inspected.orientation != 1,
                        maximum_bytes=limits.maximum_execution_bytes,
                        cancellation=cancellation,
                        deadline=deadline,
                    )
                    if role == "mask"
                    else encode_image_reference(
                        image_bytes,
                        inspected,
                        execution,
                        limits.maximum_execution_bytes,
                        cancellation,
                        deadline,
                    )
                )
            check_cancellation_deadline(
                cancellation.thread_event, deadline, operation="image_input.inspect"
            )
            if execution_bytes is None and len(image_bytes) > limits.maximum_execution_bytes:
                raise PayloadTooLargeError("The image exceeds the permitted execution byte limit.")
            return PreparedImageInput(
                inspected.content_type,
                source,
                execution,
                inspected.orientation,
                inspected.has_alpha,
                execution_bytes,
            )
    except ValidationError as exception:
        if exception.public_message is not None:
            raise
        raise build_image_request_validation_error(
            f"{exception.message} Select a supported image.", param=param
        ) from exception
    except PayloadTooLargeError as exception:
        if inspecting and can_isolate:
            raise ImageDecodeRequiresIsolation(
                "The source requires isolated image decoding."
            ) from exception
        raise build_image_input_limit_error(
            f"{exception.message} Select a smaller image.",
            param=param,
            details=(
                {
                    "limit_type": "source_pixels",
                    "maximum_source_pixels": limits.maximum_source_pixels,
                }
                if inspecting
                else {
                    "limit_type": "execution_bytes",
                    "maximum_bytes": limits.maximum_execution_bytes,
                }
            ),
        ) from exception
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exception:
        if can_isolate and inspecting:
            raise ImageDecodeRequiresIsolation(
                "The source requires isolated image decoding."
            ) from exception
        raise build_image_input_limit_error(
            "The image exceeds the permitted decoded pixel limit. Select a smaller image.",
            param=param,
            details={
                "limit_type": "source_pixels",
                "maximum_source_pixels": limits.maximum_source_pixels,
            },
        ) from exception
    except (
        UnidentifiedImageError,
        SyntaxError,
        ValueError,
        OSError,
    ) as exception:
        raise build_image_request_validation_error(
            "The image is corrupt or cannot be prepared. Select a supported image.", param=param
        ) from exception
