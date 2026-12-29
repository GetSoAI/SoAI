"""SoAI - Built-in media model and runtime classification [backend/core/media/built_in_media_catalog.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.media.built_in_image_identity import (
    is_built_in_image_runtime,
    is_built_in_image_universal_id,
)
from core.media.built_in_speech_catalog import (
    BUILT_IN_SPEECH_RUNTIME,
    find_built_in_speech_model,
)

__all__ = (
    "is_built_in_media_model",
    "is_built_in_media_runtime",
    "is_reserved_plugin_name",
    "require_unreserved_plugin_name",
)


def is_built_in_media_runtime(plugin_name: str) -> bool:
    return plugin_name == BUILT_IN_SPEECH_RUNTIME or is_built_in_image_runtime(plugin_name)


def is_reserved_plugin_name(value: str) -> bool:
    return is_built_in_media_runtime(value.strip().lower())


def require_unreserved_plugin_name(value: str, *, field_name: str) -> str:
    if is_reserved_plugin_name(value):
        raise ValidationError(f"{field_name} '{value}' is reserved for a built-in SoAI runtime.")
    return value


def is_built_in_media_model(universal_id: str) -> bool:
    if is_built_in_image_universal_id(universal_id):
        return True
    speech = find_built_in_speech_model(universal_id)
    return speech is not None
