"""SoAI - Strict Studio preset V1 canonicalization [backend/core/studio_presets/canonicalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_outcome_fields import require_image_request_seed
from core.media.image_request_codec import IMAGE_PROMPT_MAX_CHARS
from core.media.image_request_fields import require_image_noise_percent
from core.presets.field_validation import finite_number, require_enum, strict_bool, strict_int
from core.presets.strict_sections import canonicalize_strict_sections
from core.presets.text_canonicalization import (
    canonicalize_trimmed_text,
    require_unicode_scalar_text,
)
from core.studio.delivery_encoding import require_studio_output_encoding
from core.studio.output_count import require_studio_total_count
from core.studio_presets.constants import (
    STUDIO_PRESET_BACKDROPS,
    STUDIO_PRESET_MAX_MODEL_ID_CHARS,
    STUDIO_PRESET_MODES,
    STUDIO_PRESET_OUTPUT_ASPECTS,
    STUDIO_PRESET_OVERRIDE_FIELDS,
    STUDIO_PRESET_SEED_MODES,
    studio_preset_section_fields,
)
from core.types.json import JSONDict, JSONValue
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX

if TYPE_CHECKING:
    from core.presets.contracts import PresetSections

__all__ = (
    "canonicalize_studio_preset_field",
    "canonicalize_studio_preset_sections",
)

_SIZE_KEY_PATTERN_TEXT = r"automatic|custom|[1-9][0-9]{0,15}x[1-9][0-9]{0,15}"
_OUTPUT_MODES = frozenset({"native", "original", "custom"})


def _model_id(value: JSONValue, *, field: str) -> str:
    normalized = canonicalize_trimmed_text(value, field=field, nullable=False)
    if normalized is None or len(normalized) > STUDIO_PRESET_MAX_MODEL_ID_CHARS:
        raise ValidationError(
            f"{field} must contain at most {STUDIO_PRESET_MAX_MODEL_ID_CHARS} Unicode code points."
        )
    return normalized


def _prompt_text(value: JSONValue, *, field: str) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string.")
    if len(value) > IMAGE_PROMPT_MAX_CHARS:
        raise ValidationError(f"{field} must contain at most {IMAGE_PROMPT_MAX_CHARS} characters.")
    return require_unicode_scalar_text(value, field=field)


def _positive_integer(value: JSONValue, *, field: str) -> int:
    result = strict_int(value, field=field, minimum=1, maximum=JAVASCRIPT_SAFE_INTEGER_MAX)
    if result is None:
        raise ValidationError(f"{field} must be an integer.")
    return result


def _positive_number(value: JSONValue, *, field: str) -> float:
    result = finite_number(
        value, field=field, minimum=0.0, maximum=float(JAVASCRIPT_SAFE_INTEGER_MAX)
    )
    if result == 0.0:
        raise ValidationError(f"{field} must be greater than 0.")
    return result


def _size_key(value: JSONValue, *, field: str) -> str:
    if not isinstance(value, str) or re.fullmatch(_SIZE_KEY_PATTERN_TEXT, value) is None:
        raise ValidationError(f"{field} must be automatic, custom, or a WIDTHxHEIGHT size key.")
    return value


def _seed(value: JSONValue, *, field: str) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string.")
    if value:
        try:
            require_image_request_seed(value)
        except ValidationError as exception:
            raise ValidationError(
                f"{field} must be empty or a canonical decimal seed."
            ) from exception
    return value


def _output(value: JSONValue, *, field: str) -> JSONDict:
    if not isinstance(value, Mapping):
        raise ValidationError(f"{field} must be an object.")
    mode = require_enum(value.get("mode"), field=f"{field}.mode", allowed=_OUTPUT_MODES)
    if mode != "custom":
        if set(value) != {"mode"}:
            raise ValidationError(f"{field} contains unsupported fields.")
        return {"mode": mode}
    if not {"mode", "width", "height"} <= set(value) <= {"mode", "width", "height", "aspect"}:
        raise ValidationError(f"{field} must contain mode, width, height and an optional aspect.")
    canonical: JSONDict = {
        "mode": mode,
        "width": _positive_integer(value["width"], field=f"{field}.width"),
        "height": _positive_integer(value["height"], field=f"{field}.height"),
    }
    if "aspect" in value:
        canonical["aspect"] = require_enum(
            value["aspect"], field=f"{field}.aspect", allowed=STUDIO_PRESET_OUTPUT_ASPECTS
        )
    return canonical


def _override_number(value: JSONValue, *, field: str, maximum: float) -> int | float:
    number = finite_number(value, field=field, minimum=0.0, maximum=maximum)
    return value if isinstance(value, int) else number


def _overrides(value: JSONValue, *, field: str) -> JSONDict:
    if not isinstance(value, Mapping):
        raise ValidationError(f"{field} must be an object.")
    if set(value).difference(STUDIO_PRESET_OVERRIDE_FIELDS):
        raise ValidationError(f"{field} contains unsupported fields.")
    return {
        key: _override_number(
            entry,
            field=f"{field}.{key}",
            maximum=1.0 if key == "strength" else float(JAVASCRIPT_SAFE_INTEGER_MAX),
        )
        for key, entry in value.items()
    }


def _generation_field(field: str, value: JSONValue) -> JSONValue:
    path = f"generation.{field}"
    if field == "mode":
        return require_enum(value, field=path, allowed=STUDIO_PRESET_MODES)
    if field in {"model_id", "upscaler_id"}:
        return _model_id(value, field=path)
    if field == "size_key":
        return _size_key(value, field=path)
    if field in {"custom_width", "custom_height"}:
        return _positive_integer(value, field=path)
    if field == "output":
        return _output(value, field=path)
    if field == "count":
        return require_studio_total_count(value)
    if field == "count_custom":
        return strict_bool(value, field=path)
    if field == "overrides":
        return _overrides(value, field=path)
    if field == "negative_prompt":
        return _prompt_text(value, field=path)
    if field == "noise_percent":
        return require_image_noise_percent(value, field=path)
    if field == "seed_mode":
        return require_enum(value, field=path, allowed=STUDIO_PRESET_SEED_MODES)
    return _seed(value, field=path)


def _prompt_field(field: str, value: JSONValue) -> JSONValue:
    path = f"prompt.{field}"
    if field == "prompt":
        return _prompt_text(value, field=path)
    if field == "translate":
        return strict_bool(value, field=path)
    return _model_id(value, field=path)


def _upscale_field(field: str, value: JSONValue) -> JSONValue:
    path = f"upscale.{field}"
    if field == "model_id":
        return _model_id(value, field=path)
    if field == "factor":
        return _positive_number(value, field=path)
    return _positive_integer(value, field=path)


def _display_field(field: str, value: JSONValue) -> JSONValue:
    path = f"display.{field}"
    if field == "output_encoding":
        return require_studio_output_encoding(value)
    if field == "image_backdrop":
        return require_enum(value, field=path, allowed=STUDIO_PRESET_BACKDROPS)
    return strict_bool(value, field=path)


def canonicalize_studio_preset_field(section: str, field: str, value: JSONValue) -> JSONValue:
    fields = studio_preset_section_fields(section)
    if fields is None or field not in fields:
        raise ValidationError(f"Unsupported studio preset field: {section}.{field}.")
    if section == "generation":
        return _generation_field(field, value)
    if section == "prompt":
        return _prompt_field(field, value)
    if section == "upscale":
        return _upscale_field(field, value)
    return _display_field(field, value)


def canonicalize_studio_preset_sections(value: JSONValue) -> PresetSections:
    return canonicalize_strict_sections(
        value,
        label="Studio preset",
        section_fields=studio_preset_section_fields,
        canonicalize_field=canonicalize_studio_preset_field,
    )
