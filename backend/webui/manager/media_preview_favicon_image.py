"""SoAI - Favicon decoding for WebUI media previews [backend/webui/manager/media_preview_favicon_image.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from io import BytesIO
from zlib import error

from PIL import Image, UnidentifiedImageError

from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.image_inspection import open_inspected_image

__all__ = ("FAVICON_MAX_BYTES", "prepare_favicon_png")

FAVICON_MAX_BYTES = 256 * 1024
FAVICON_CONTENT_TYPES = frozenset(
    {"image/x-icon", "image/png", "image/jpeg", "image/gif", "image/webp"}
)


def prepare_favicon_png(payload: bytes) -> bytes | None:
    try:
        with open_inspected_image(
            payload,
            maximum_bytes=FAVICON_MAX_BYTES,
            maximum_pixels=512 * 512,
            animation="first_frame",
            allowed_content_types=FAVICON_CONTENT_TYPES,
            orientation_policy="permissive",
        ) as inspected:
            with inspected.image.convert("RGBA") as resized:
                resized.thumbnail((32, 32), Image.Resampling.LANCZOS)
                with Image.frombytes("RGBA", resized.size, resized.tobytes()) as clean:
                    with BytesIO() as output:
                        clean.save(output, format="PNG")
                        return output.getvalue()
    except (
        PayloadTooLargeError,
        ValidationError,
        Image.DecompressionBombError,
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        EOFError,
        error,
    ):
        return None
