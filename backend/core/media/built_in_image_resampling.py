"""SoAI - Back-projection and nearest-neighbour image enlargement [backend/core/media/built_in_image_resampling.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy
from PIL import Image

from core.concurrency.cancellation import check_cancellation_deadline
from core.media.built_in_image_identity import BACK_PROJECTION_PASSES
from core.media.image_lanczos_resampling import canonical_resampling_image

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.image_contracts import ImageGeometry

__all__ = (
    "resample_image_back_projected",
    "resample_image_nearest",
)


def resample_image_nearest(
    image: Image.Image,
    target: ImageGeometry,
    *,
    has_alpha: bool,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
) -> Image.Image:
    with canonical_resampling_image(image, has_alpha=has_alpha) as converted:
        check_cancellation_deadline(cancellation.thread_event, deadline, operation=operation)
        return converted.resize((target.width, target.height), Image.Resampling.NEAREST)


def _back_project(
    band: Image.Image,
    target: ImageGeometry,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
) -> Image.Image:
    size = (target.width, target.height)
    with band.convert("F") as low:
        observed = numpy.asarray(low)
        estimate = numpy.asarray(low.resize(size, Image.Resampling.LANCZOS))
    for _pass in range(BACK_PROJECTION_PASSES):
        check_cancellation_deadline(cancellation.thread_event, deadline, operation=operation)
        with Image.fromarray(estimate) as current:
            with current.resize(band.size, Image.Resampling.LANCZOS) as reduced:
                residual = observed - numpy.asarray(reduced)
        with Image.fromarray(residual) as low_residual:
            with low_residual.resize(size, Image.Resampling.LANCZOS) as correction:
                estimate = estimate + numpy.asarray(correction)
    return Image.fromarray(numpy.rint(numpy.clip(estimate, 0, 255)).astype(numpy.uint8))


def resample_image_back_projected(
    image: Image.Image,
    target: ImageGeometry,
    *,
    has_alpha: bool,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
) -> Image.Image:
    with canonical_resampling_image(image, has_alpha=has_alpha) as converted:
        working_mode = "RGBa" if converted.mode == "RGBA" else converted.mode
        with converted.convert(working_mode) as working:
            bands = tuple(
                _back_project(band, target, cancellation, deadline, operation)
                for band in working.split()
            )
        with Image.merge(working_mode, bands) as merged:
            return merged.convert(converted.mode)
