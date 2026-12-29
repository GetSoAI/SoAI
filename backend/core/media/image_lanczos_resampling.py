"""SoAI - Lanczos image resampling and bounded lossless-first encoding [backend/core/media/image_lanczos_resampling.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import ExitStack, nullcontext
from typing import TYPE_CHECKING

from PIL import Image, ImageOps

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.media.image_contracts import ImageGeometry
from core.media.image_delivery_geometry import (
    maximum_aspect_locked_geometry,
    rounds_to_image_geometry,
)

if TYPE_CHECKING:
    from core.media.image_contracts import ImageDeliveryFraming


__all__ = (
    "canonical_resampling_image",
    "has_high_depth_grayscale",
    "resample_image_lanczos",
)

_SIXTEEN_BIT_INTEGER_MODES = frozenset({"I", "I;16", "I;16B", "I;16L", "I;16N"})


def _scale_sixteen_bit_sample(value: float) -> float:
    return value / 256


def has_high_depth_grayscale(image: Image.Image) -> bool:
    return image.mode in _SIXTEEN_BIT_INTEGER_MODES


def canonical_resampling_image(image: Image.Image, *, has_alpha: bool) -> Image.Image:
    if has_high_depth_grayscale(image):
        with image.point(_scale_sixteen_bit_sample) as scaled:
            return scaled.convert("L")
    return image.convert("RGBA" if has_alpha else "RGB")


def resample_image_lanczos(
    image: Image.Image,
    target: ImageGeometry,
    *,
    has_alpha: bool,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
    framing: ImageDeliveryFraming | None = None,
    source_box: tuple[int, int, int, int] | None = None,
    preserve_grayscale: bool = False,
    preserve_high_depth: bool = False,
) -> Image.Image:
    color_mode = "RGBA" if has_alpha else "RGB"
    with (
        nullcontext(image)
        if image.mode == color_mode
        or (preserve_grayscale and image.mode in ("L", "LA"))
        or (preserve_high_depth and image.mode == "I;16" and not has_alpha)
        else canonical_resampling_image(image, has_alpha=has_alpha)
    ) as converted:
        check_cancellation_deadline(cancellation.thread_event, deadline, operation=operation)
        size = (target.width, target.height)
        with (
            converted.crop(source_box) if source_box is not None else nullcontext(converted)
        ) as source:
            if (
                framing == "center" and source.width * target.height != source.height * target.width
            ) or (
                framing == "cover"
                and not rounds_to_image_geometry(ImageGeometry(*source.size), target)
            ):
                return ImageOps.fit(source, size, method=Image.Resampling.LANCZOS)
            if framing == "contain":
                content = maximum_aspect_locked_geometry(ImageGeometry(*source.size), target)
                if content != target:
                    with source.resize(
                        (content.width, content.height), Image.Resampling.LANCZOS
                    ) as fitted:
                        check_cancellation_deadline(
                            cancellation.thread_event, deadline, operation=operation
                        )
                        with ExitStack() as allocation:
                            canvas = Image.new(source.mode, size)
                            allocation.callback(canvas.close)
                            canvas.paste(
                                fitted,
                                (
                                    (target.width - content.width) // 2,
                                    (target.height - content.height) // 2,
                                ),
                            )
                            allocation.pop_all()
                            return canvas
            return source.resize(size, Image.Resampling.LANCZOS)
