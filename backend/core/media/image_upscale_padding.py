"""SoAI - Edge padding for verified upscale inputs [backend/core/media/image_upscale_padding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING

from PIL import Image

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import PayloadTooLargeError, StateError
from core.files.image_inspection import open_inspected_image
from core.media.image_conversion import encode_delivery_pixels, open_image_encoding_pixels
from core.media.image_delivery_geometry import rounds_to_image_geometry
from core.media.image_encoding import (
    read_image_icc_profile,
)
from core.media.image_lanczos_resampling import (
    resample_image_lanczos,
)
from core.media.image_request_errors import build_image_input_limit_error

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.image_contracts import ImageGeometry
    from core.media.image_source_constraints import ImageUpscalePadding

__all__ = ("prepare_padded_upscale_input",)

_OPERATION = "image_input.pad_upscale"


def _paste_stretched_edge(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    size: tuple[int, int],
    offset: tuple[int, int],
) -> None:
    if min(size) > 0:
        with canvas.crop(box) as edge, edge.resize(size, Image.Resampling.NEAREST) as border:
            canvas.paste(border, offset)


def prepare_padded_upscale_input(
    content: bytes,
    padding: ImageUpscalePadding,
    *,
    content_type: str,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    source_geometry: ImageGeometry | None = None,
) -> bytes:
    check_cancellation_deadline(cancellation.thread_event, deadline, operation=_OPERATION)
    geometry = source_geometry or padding.content
    with open_inspected_image(
        content,
        maximum_bytes=len(content),
        maximum_pixels=geometry.width * geometry.height,
        animation="reject",
        allowed_content_types=frozenset({content_type}),
    ) as inspected:
        if inspected.orientation != 1 or (inspected.width, inspected.height) != (
            geometry.width,
            geometry.height,
        ):
            raise StateError("Verified upscale content differs from its prepared geometry.")
        left, top, right, bottom = padding.scaled_box(1)
        width, height = padding.canvas.width, padding.canvas.height
        with open_image_encoding_pixels(
            content,
            inspected,
            "image/png",
            cancellation,
            deadline,
            operation="image_input.pad_upscale",
            resampling=True,
        ) as (prepared, _, chunks):
            with (
                (
                    nullcontext(prepared)
                    if prepared.mode in {"RGB", "RGBA", "I;16"}
                    and "transparency" not in prepared.info
                    else prepared.convert("RGBA" if inspected.has_alpha else "RGB")
                ) as decoded,
                (
                    resample_image_lanczos(
                        decoded,
                        padding.content,
                        has_alpha=inspected.has_alpha,
                        preserve_high_depth=True,
                        cancellation=cancellation,
                        deadline=deadline,
                        operation=_OPERATION,
                        framing=(
                            None
                            if rounds_to_image_geometry(geometry, padding.content, minimum_side=1)
                            else "cover"
                        ),
                    )
                    if geometry != padding.content
                    else nullcontext(decoded)
                ) as image,
                Image.new(image.mode, (width, height)) as canvas,
            ):
                canvas.paste(image, (left, top))
                _paste_stretched_edge(
                    canvas, (left, top, left + 1, bottom), (left, image.height), (0, top)
                )
                _paste_stretched_edge(
                    canvas,
                    (right - 1, top, right, bottom),
                    (width - right, image.height),
                    (right, top),
                )
                _paste_stretched_edge(canvas, (0, top, width, top + 1), (width, top), (0, 0))
                _paste_stretched_edge(
                    canvas, (0, bottom - 1, width, bottom), (width, height - bottom), (0, bottom)
                )
                try:
                    return encode_delivery_pixels(
                        canvas,
                        content_type="image/png",
                        exif=b"",
                        icc_profile=read_image_icc_profile(prepared),
                        png_color_chunks=chunks,
                        maximum_bytes=maximum_bytes,
                        cancellation=cancellation,
                        deadline=deadline,
                        operation=_OPERATION,
                        limit_message="The aligned image exceeds the permitted input byte limit. Select a smaller image.",
                    )
                except PayloadTooLargeError as failure:
                    raise build_image_input_limit_error(
                        failure.message,
                        param="image",
                        details={"limit_type": "execution_bytes", "maximum_bytes": maximum_bytes},
                    ) from failure
