"""SoAI - Bounded static and animated vision preparation [backend/core/media/vision_image_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import math
from dataclasses import replace
from typing import TYPE_CHECKING

from PIL import Image, UnidentifiedImageError
from PIL.GifImagePlugin import GifImageFile
from PIL.WebPImagePlugin import WebPImageFile

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.image_inspection import open_inspected_image, require_image_pixel_limit
from core.media.image_contracts import ImageGeometry
from core.media.image_exif_inspection import inspect_image_exif
from core.media.uniform_sampling import select_uniform_indices
from core.media.vision_image_contracts import (
    VISION_MAXIMUM_DECODED_ANIMATION_PIXELS,
    VISION_MAXIMUM_SOURCE_FRAMES,
    PreparedVisionFrame,
    PreparedVisionImage,
)
from core.media.vision_image_encoding import encode_vision_frame

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.vision_image_contracts import VisionPreparationOptions
    from core.media.vision_image_policy import VisionImagePolicy

__all__ = ("prepare_vision_image", "verify_prepared_vision_source")


def _animation_frame_count(image: GifImageFile | WebPImageFile) -> int:
    return image.n_frames


def _duration_ms(image: Image.Image) -> float | None:
    value = image.info.get("duration")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    duration = float(value)
    return duration if math.isfinite(duration) and duration >= 0 else None


def prepare_vision_image(
    source: bytes,
    options: VisionPreparationOptions,
    *,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> PreparedVisionImage:
    check_cancellation_deadline(cancellation.thread_event, deadline, operation="vision-image")
    source_pixel_limit = Image.MAX_IMAGE_PIXELS
    if source_pixel_limit is None or source_pixel_limit <= 0:
        raise ValidationError("The image decoder source pixel limit is unavailable.")
    try:
        with open_inspected_image(
            source,
            maximum_bytes=options.maximum_source_bytes,
            maximum_pixels=source_pixel_limit,
            animation="first_frame",
            orientation_policy="permissive",
        ) as inspected:
            if inspected.animated and options.animation_policy == "reject":
                raise ValidationError("Image format adaptation requires a static source image.")
            geometry = ImageGeometry(inspected.width, inspected.height)
            target = options.geometry(geometry)
            metadata = inspect_image_exif(inspected.image) if options.include_exif else {}
            image = inspected.image
            source_canvas = image.size
            animated = inspected.animated and isinstance(image, GifImageFile | WebPImageFile)
            total_frames = (
                _animation_frame_count(image)
                if animated and isinstance(image, GifImageFile | WebPImageFile)
                else 1
            )
            check_cancellation_deadline(
                cancellation.thread_event, deadline, operation="vision-image"
            )
            if animated and (
                total_frames > VISION_MAXIMUM_SOURCE_FRAMES
                or total_frames * inspected.width * inspected.height
                > VISION_MAXIMUM_DECODED_ANIMATION_PIXELS
            ):
                raise PayloadTooLargeError(
                    "The animation exceeds the source frame or decoded pixel allowance."
                )
            selected_count = 1
            if animated:
                selected_count = min(
                    total_frames,
                    options.maximum_animation_frames,
                    options.maximum_animation_pixels // (target.width * target.height),
                )
                if selected_count <= 0:
                    raise PayloadTooLargeError(
                        "The animation exceeds its prepared pixel allowance."
                    )
            selected = options.frame_indices or select_uniform_indices(total_frames, selected_count)
            if selected[-1] >= total_frames:
                raise ValidationError("A selected animation frame is outside the source.")
            if (
                animated
                and len(selected) * target.width * target.height > options.maximum_animation_pixels
            ):
                raise PayloadTooLargeError(
                    "The selected animation frames exceed the prepared pixel allowance."
                )
            frames: list[PreparedVisionFrame] = []
            failures: list[int] = []
            remaining_chars = options.maximum_encoded_chars
            if animated and options.maximum_animation_encoded_chars is not None:
                remaining_chars = min(remaining_chars, options.maximum_animation_encoded_chars)
            timestamp: float | None = 0.0
            cumulative_pixels = 0
            image = inspected.image
            for index in range(total_frames):
                check_cancellation_deadline(
                    cancellation.thread_event, deadline, operation="vision-image"
                )
                try:
                    image.seek(index)
                    if animated and image.size != source_canvas:
                        raise ValidationError(
                            "An animation frame extends beyond its source canvas."
                        )
                    require_image_pixel_limit(image, source_pixel_limit)
                    cumulative_pixels += image.width * image.height
                    if animated and cumulative_pixels > VISION_MAXIMUM_DECODED_ANIMATION_PIXELS:
                        raise PayloadTooLargeError(
                            "The animation exceeds the cumulative decoded pixel allowance."
                        )
                    image.load()
                    duration = _duration_ms(image) if animated else None
                    if index in selected:
                        current = replace(
                            inspected,
                            image=image,
                            has_alpha="A" in image.getbands() or "transparency" in image.info,
                        )
                        prepared = encode_vision_frame(
                            source,
                            current,
                            target,
                            options,
                            index=index,
                            duration_ms=duration,
                            timestamp_ms=timestamp if animated else None,
                            remaining_chars=remaining_chars,
                            cancellation=cancellation,
                            deadline=deadline,
                        )
                        frames.append(prepared)
                        remaining_chars -= 4 * ((len(prepared.data) + 2) // 3)
                except TimeoutError:
                    if not frames:
                        raise
                    failures.extend(frame_index for frame_index in selected if frame_index >= index)
                    break
                except (
                    OSError,
                    EOFError,
                    SyntaxError,
                    ValueError,
                    ValidationError,
                    PayloadTooLargeError,
                ):
                    if not frames:
                        raise
                    failures.extend(frame_index for frame_index in selected if frame_index >= index)
                    break
                timestamp = (
                    timestamp + duration if timestamp is not None and duration is not None else None
                )
            if not frames:
                raise ValidationError("The primary vision image could not be prepared.")
            return PreparedVisionImage(
                hashlib.sha256(source).hexdigest(),
                len(source),
                inspected.content_type,
                geometry,
                inspected.orientation,
                tuple(frames),
                total_frames,
                tuple(failures),
                (
                    "degraded"
                    if failures
                    else "sampled" if len(selected) < total_frames else "complete"
                ),
                metadata,
            )
    except TimeoutError:
        raise
    except (
        OSError,
        SyntaxError,
        UnidentifiedImageError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exception:
        raise ValidationError("The image is corrupt or cannot be prepared safely.") from exception


def verify_prepared_vision_source(
    source: bytes, policy: VisionImagePolicy, options: VisionPreparationOptions
) -> PreparedVisionImage:
    if (
        hashlib.sha256(source).hexdigest() != policy.prepared_sha256
        or 4 * ((len(source) + 2) // 3) > options.maximum_encoded_chars
        or policy.content_type not in options.formats
    ):
        raise ValidationError("The prepared image differs from its owned preparation policy.")
    transformations_requested = any(
        value is not None
        for value in (options.crop, options.resize_width, options.resize_height, options.background)
    )
    if (
        transformations_requested
        or options.include_exif
        or options.frame_indices not in (None, (0,))
    ):
        raise ValidationError("Prepared image reuse cannot apply new inspection transformations.")
    with open_inspected_image(
        source,
        maximum_bytes=options.maximum_source_bytes,
        maximum_pixels=options.maximum_pixels,
        animation="reject",
        allowed_content_types=frozenset({policy.content_type}),
    ) as inspected:
        if (
            (inspected.width, inspected.height) != (policy.width, policy.height)
            or inspected.orientation != 1
            or inspected.image.getexif()
        ):
            raise ValidationError("The prepared image has inconsistent normalized metadata.")
        geometry = ImageGeometry(inspected.width, inspected.height)
        frame = PreparedVisionFrame(
            0,
            policy.content_type,
            source,
            geometry,
            policy.prepared_sha256,
            None,
            None,
            inspected.has_alpha,
            ("validated_prepared",),
        )
    return PreparedVisionImage(
        policy.prepared_sha256,
        len(source),
        policy.content_type,
        geometry,
        1,
        (frame,),
        1,
        (),
        "complete",
        {},
    )
