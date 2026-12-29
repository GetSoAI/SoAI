"""SoAI - Shared image payload source presence and ordering [backend/core/media/image_request_sources.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.media.image_request_errors import build_image_request_validation_error
from core.types.json import JSONValue

__all__ = ("read_image_request_sources", "image_request_has_mask")


def read_image_request_sources(
    payload: Mapping[str, JSONValue | tuple[JSONValue, ...]],
) -> tuple[JSONValue, ...]:
    references = payload.get("images", payload.get("image_temp_paths", ()))
    if not isinstance(references, list | tuple):
        raise build_image_request_validation_error(
            "Image references must be an ordered collection. Supply the model's supported input images in order.",
            param="image",
        )
    return tuple(references)


def image_request_has_mask(payload: Mapping[str, JSONValue]) -> bool:
    return payload.get("mask") is not None or payload.get("mask_temp_path") is not None
