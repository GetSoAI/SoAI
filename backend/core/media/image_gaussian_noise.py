"""SoAI - Bounded Gaussian grain for owned delivery pixels [backend/core/media/image_gaussian_noise.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from numpy import array, clip, float32, random, rint, stack, uint8
from PIL.Image import fromarray, frombytes, new

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import ValidationError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from PIL.Image import Image

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol

__all__ = ("ImageNoiseFormatError", "apply_image_gaussian_noise", "reduce_high_depth_grayscale")

_TILE_PIXELS = 262144


class ImageNoiseFormatError(ValidationError):
    __slots__ = ()


def _tiles(image: Image) -> Iterator[tuple[int, int, int, int]]:
    tile_width = min(image.width, _TILE_PIXELS)
    tile_height = _TILE_PIXELS // tile_width
    for top in range(0, image.height, tile_height):
        for left in range(0, image.width, tile_width):
            yield (
                left,
                top,
                min(left + tile_width, image.width),
                min(top + tile_height, image.height),
            )


@contextmanager
def reduce_high_depth_grayscale(
    image: Image,
    color_key: int | None,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
    *,
    sample_table: Sequence[int] | None = None,
) -> Generator[Image]:
    table = array(sample_table, dtype=uint8) if sample_table is not None else None
    with new("L" if color_key is None else "LA", image.size) as expanded:
        for box in _tiles(image):
            check_cancellation_deadline(cancellation.thread_event, deadline, operation=operation)
            with image.crop(box) as tile:
                samples = array(tile)
                levels = (samples >> 8).astype(uint8) if table is None else table[samples]
                if color_key is not None:
                    opacity = (samples != color_key).astype(uint8) * 255
                    levels = stack((levels, opacity), axis=-1)
                with fromarray(levels) as converted:
                    expanded.paste(converted, box[:2])
        yield expanded


def apply_image_gaussian_noise(
    image: Image,
    percentage: int,
    sha256_hex: str,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
) -> None:
    generator = random.Generator(random.PCG64(int(sha256_hex, 16)))
    maximum = 65535 if image.mode == "I;16" else 255
    scale = maximum * percentage / 100
    color_key = image.info.get("transparency") if image.mode == "I;16" else None
    for box in _tiles(image):
        check_cancellation_deadline(cancellation.thread_event, deadline, operation=operation)
        with image.crop(box) as tile:
            pixels = array(tile)
            offsets = generator.standard_normal((tile.height, tile.width), dtype=float32)
            offsets *= scale
            rint(offsets, out=offsets)
            if image.mode in ("LA", "RGBA"):
                offsets[pixels[:, :, -1] == 0] = 0
                colors = pixels[:, :, :-1]
            elif image.mode == "CMYK":
                colors = pixels[:, :, -1:]
                offsets *= -1
            else:
                colors = pixels
            if isinstance(color_key, int):
                offsets[colors == color_key] = 0
            changes = colors + (offsets if colors.ndim == 2 else offsets[:, :, None])
            clip(changes, 0, maximum, out=changes)
            if isinstance(color_key, int):
                collisions = (changes == color_key) & (colors != color_key)
                changes[collisions & (colors < color_key)] = color_key - 1
                changes[collisions & (colors > color_key)] = color_key + 1
            colors[:] = changes
            with frombytes(image.mode, tile.size, pixels.tobytes()) as changed:
                image.paste(changed, box[:2])
