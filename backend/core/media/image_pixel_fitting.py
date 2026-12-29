"""SoAI - Aspect-preserving image pixel ceiling fitting [backend/core/media/image_pixel_fitting.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = ("fit_image_pixel_dimensions",)


def fit_image_pixel_dimensions(
    *,
    width: int,
    height: int,
    max_pixels: int,
) -> tuple[int, int]:
    pixel_limit = max(1, int(max_pixels))
    source_pixels = width * height
    if source_pixels <= pixel_limit:
        return (width, height)
    scale = (pixel_limit / source_pixels) ** 0.5
    target_width = max(1, int(width * scale))
    target_height = max(1, int(height * scale))
    while target_width * target_height > pixel_limit:
        if target_width >= target_height:
            target_width = max(1, target_width - 1)
            continue
        target_height = max(1, target_height - 1)
    return (target_width, target_height)
