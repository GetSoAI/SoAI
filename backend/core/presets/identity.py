"""SoAI - Preset identity canonicalization [backend/core/presets/identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
import unicodedata

from core.errors.exceptions import ValidationError
from core.presets.text_canonicalization import canonicalize_trimmed_text
from core.types.json import JSONValue
from core.validation.integers import is_strict_int
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX

__all__ = (
    "PRESET_LIMIT_PER_USER",
    "PRESET_MAX_NAME_CODE_POINTS",
    "canonicalize_preset_name",
    "preset_name_key",
    "require_preset_id",
    "require_preset_revision",
)

PRESET_MAX_NAME_CODE_POINTS = 255
PRESET_LIMIT_PER_USER = 100
_PRESET_ID_PATTERN_TEXT = r"preset_[0-9a-f]{32}\Z"


def canonicalize_preset_name(value: JSONValue) -> str:
    normalized = canonicalize_trimmed_text(
        value,
        field="Preset name",
        nullable=False,
    )
    if normalized is None:
        raise ValidationError("Preset name must be a non-empty string.")
    if len(normalized) > PRESET_MAX_NAME_CODE_POINTS:
        raise ValidationError(
            f"Preset name must contain at most {PRESET_MAX_NAME_CODE_POINTS} Unicode code points."
        )
    return normalized


def preset_name_key(name: str) -> str:
    canonical_name = canonicalize_preset_name(name)
    return unicodedata.normalize("NFC", canonical_name).casefold()


def require_preset_id(value: JSONValue) -> str:
    if not isinstance(value, str) or re.fullmatch(_PRESET_ID_PATTERN_TEXT, value) is None:
        raise ValidationError("Preset id is invalid.")
    return value


def require_preset_revision(value: JSONValue) -> int:
    if not is_strict_int(value) or value < 1 or value > JAVASCRIPT_SAFE_INTEGER_MAX:
        raise ValidationError("Preset revision is invalid.")
    return value
