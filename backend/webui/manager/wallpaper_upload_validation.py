"""SoAI - Wallpaper staged upload validation [backend/webui/manager/wallpaper_upload_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.files.image_signature import validate_image_signature
from core.files.image_upload_validation import IMAGE_EXTENSIONS_BY_CONTENT_TYPE
from core.files.staged_media_validation import (
    StagedMediaPolicy,
    ValidatedStagedMedia,
    validate_staged_media_upload,
)
from core.files.video_signature import VIDEO_EXTENSIONS_BY_CONTENT_TYPE, validate_video_signature

__all__ = (
    "validate_staged_wallpaper_file",
    "wallpaper_upload_policy",
)


def _detect_wallpaper_signature(first_bytes: bytes) -> tuple[bool, str | None]:
    image_signature = validate_image_signature(first_bytes)
    if image_signature[0]:
        return image_signature
    return validate_video_signature(first_bytes)


def wallpaper_upload_policy() -> StagedMediaPolicy:
    return StagedMediaPolicy(
        label="image or video",
        extensions_by_content_type=IMAGE_EXTENSIONS_BY_CONTENT_TYPE
        + VIDEO_EXTENSIONS_BY_CONTENT_TYPE,
        detect_signature=_detect_wallpaper_signature,
        prefix_bytes=64,
    )


async def validate_staged_wallpaper_file(
    *,
    staged_file_path: str,
    filename: str,
    content_type: str | None,
    declared_size_bytes: int | None,
    max_size_bytes: int,
) -> ValidatedStagedMedia:
    return await asyncio.to_thread(
        validate_staged_media_upload,
        policy=wallpaper_upload_policy(),
        staged_file_path=staged_file_path,
        original_filename=filename,
        content_type=content_type,
        declared_size_bytes=declared_size_bytes,
        max_size_bytes=max_size_bytes,
    )
