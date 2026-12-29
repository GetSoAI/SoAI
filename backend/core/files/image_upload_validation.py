"""SoAI - Shared staged image upload policy [backend/core/files/image_upload_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.files.image_signature import validate_image_signature
from core.files.staged_media_validation import StagedMediaPolicy

__all__ = (
    "IMAGE_EXTENSIONS_BY_CONTENT_TYPE",
    "image_upload_policy",
)

IMAGE_EXTENSIONS_BY_CONTENT_TYPE: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("image/png", (".png",)),
    ("image/jpeg", (".jpg", ".jpeg")),
    ("image/gif", (".gif",)),
    ("image/webp", (".webp",)),
)


def image_upload_policy() -> StagedMediaPolicy:
    return StagedMediaPolicy(
        label="image",
        extensions_by_content_type=IMAGE_EXTENSIONS_BY_CONTENT_TYPE,
        detect_signature=validate_image_signature,
        prefix_bytes=32,
    )
