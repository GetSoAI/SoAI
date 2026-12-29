"""SoAI - Shared clean inline image preparation [backend/core/files/inline_image_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.image_signature import validate_image_signature
from core.files.inline_image_payload import (
    MAX_INLINE_IMAGE_BASE64_CHARS,
    build_inline_image_payload,
)
from core.media.vision_image_contracts import (
    PreparedVisionImage,
    VisionPreparationOptions,
    vision_encoding_formats,
)
from core.media.vision_image_preparation import prepare_vision_image

if TYPE_CHECKING:
    from core.media.image_encoding import ImageEncodedFormat
    from core.types.json import JSONDict

__all__ = (
    "DEFAULT_PROMPT_RELAY_IMAGE_JPEG_QUALITY",
    "DEFAULT_PROMPT_RELAY_IMAGE_MAX_PIXELS",
    "DEFAULT_PROMPT_RELAY_IMAGE_MAX_SOURCE_BYTES",
    "PreparedInlineImage",
    "prepare_inline_image_for_prompt_relay",
    "inline_image_from_prepared_vision",
)

DEFAULT_PROMPT_RELAY_IMAGE_MAX_PIXELS = 8_000_000
DEFAULT_PROMPT_RELAY_IMAGE_JPEG_QUALITY = 90
DEFAULT_PROMPT_RELAY_IMAGE_MAX_SOURCE_BYTES = 134_217_728


@dataclass(frozen=True, slots=True)
class PreparedInlineImage:
    content_type: str
    source_content_type: str | None
    payload: JSONDict
    source_bytes: int
    encoded_chars: int
    source_width: int
    source_height: int
    prepared_width: int
    prepared_height: int
    prepared_bytes: int
    vision: PreparedVisionImage


def inline_image_from_prepared_vision(
    prepared: PreparedVisionImage, maximum_encoded_chars: int
) -> PreparedInlineImage:
    primary = prepared.frames[0]
    payload, failure = build_inline_image_payload(
        content_type=primary.content_type,
        image_bytes=primary.data,
        max_base64_chars=maximum_encoded_chars,
    )
    if payload is None:
        raise PayloadTooLargeError(failure or "The inline image exceeds its encoded allowance.")
    return PreparedInlineImage(
        primary.content_type,
        prepared.source_content_type,
        payload,
        prepared.source_bytes,
        4 * ((len(primary.data) + 2) // 3),
        prepared.source_geometry.width,
        prepared.source_geometry.height,
        primary.geometry.width,
        primary.geometry.height,
        len(primary.data),
        prepared,
    )


def prepare_inline_image_for_prompt_relay(
    *,
    image_bytes: bytes,
    declared_content_type: str | None,
    max_source_bytes: int = DEFAULT_PROMPT_RELAY_IMAGE_MAX_SOURCE_BYTES,
    max_encoded_chars: int = MAX_INLINE_IMAGE_BASE64_CHARS,
    max_pixels: int = DEFAULT_PROMPT_RELAY_IMAGE_MAX_PIXELS,
    jpeg_quality: int = DEFAULT_PROMPT_RELAY_IMAGE_JPEG_QUALITY,
    allow_image_candidate: bool = False,
    formats: tuple[ImageEncodedFormat, ...] | None = None,
) -> tuple[PreparedInlineImage | None, str | None]:
    if len(image_bytes) > max(1, int(max_source_bytes)):
        return None, "Image source exceeded the size limit."
    valid, detected = validate_image_signature(image_bytes[:32])
    declared_candidate = (
        declared_content_type is not None
        and declared_content_type.strip().lower().startswith("image/")
        and declared_content_type.strip().lower() != "image/svg+xml"
    )
    if not (valid and detected) and not declared_candidate and not allow_image_candidate:
        return None, "Unsupported image signature."
    try:
        options = VisionPreparationOptions(
            maximum_source_bytes=max_source_bytes,
            maximum_encoded_chars=max_encoded_chars,
            maximum_pixels=max_pixels,
            jpeg_quality=jpeg_quality,
            formats=formats if formats is not None else vision_encoding_formats("image/webp"),
        )
        prepared = prepare_vision_image(
            image_bytes,
            options,
            cancellation=CancellationToken("inline-image"),
            deadline=deadline_after(30),
        )
        return inline_image_from_prepared_vision(prepared, max_encoded_chars), None
    except TimeoutError:
        return None, "Image preparation exceeded its deadline."
    except PayloadTooLargeError:
        return None, "Image preparation exceeded a configured resource limit."
    except (OSError, SyntaxError, ValueError, ValidationError):
        return None, "Image processing failed; image data is corrupt or unsupported."
