"""SoAI - Dependency-light image outcome field codecs [backend/core/media/image_outcome_fields.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import re
from collections.abc import Mapping

from core.errors.exceptions import ValidationError
from core.errors.payload import ErrorPublicPayload
from core.types.dict import FrozenJsonDict, freeze_json_dict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.integers import coerce_exact_int_or_none, is_non_negative_strict_int
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from core.validation.record_fields import require_non_empty_str

__all__ = (
    "decode_image_actual_seed",
    "require_image_request_seed",
    "decode_image_failure",
    "encode_image_failure",
    "is_safe_image_detail_identifier",
    "project_image_failure_details",
    "require_canonical_image_failure",
)

_DETAIL_IDENTIFIER = r"[a-z0-9][a-z0-9_.-]{0,63}"
_DETAIL_INDEX_MAXIMUM = 256
_DETAIL_INDEX_KEYS = frozenset({"blocked_indices", "failed_indices", "saved_indices"})
_DETAIL_INTEGER_KEYS = frozenset(
    {
        "actual_tokens",
        "height",
        "height_alignment",
        "index",
        "maximum_bytes",
        "maximum_count",
        "maximum_height",
        "maximum_pixels",
        "maximum_source_pixels",
        "maximum_width",
        "minimum_count",
        "minimum_height",
        "minimum_width",
        "requested_count",
        "source_alignment",
        "source_height",
        "source_width",
        "token_limit",
        "width",
        "width_alignment",
    }
)
_DETAIL_IDENTIFIER_KEYS = frozenset({"field", "parameter", "parameter_type", "reason", "tokenizer"})
_DETAIL_NUMBER_KEYS = frozenset({"maximum", "minimum"})
_DETAIL_CHOICE_MAXIMUM = 16
_DETAIL_CHOICE_TEXT_MAXIMUM = 64
_DETAIL_TARGET_KEYS = frozenset({"height", "scale_factor", "width"})
_DETAIL_SIZE_KEYS = frozenset({"height", "width"})


def _detail_integer(value: JSONValue) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value <= JAVASCRIPT_SAFE_INTEGER_MAX
    )


def is_safe_image_detail_identifier(value: JSONValue) -> bool:
    return isinstance(value, str) and re.fullmatch(_DETAIL_IDENTIFIER, value) is not None


def _detail_number(value: JSONValue) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and abs(value) <= JAVASCRIPT_SAFE_INTEGER_MAX
    )


def _detail_choice(value: JSONValue) -> bool:
    if isinstance(value, str):
        return 0 < len(value) <= _DETAIL_CHOICE_TEXT_MAXIMUM and value.isprintable()
    return isinstance(value, bool) or _detail_number(value)


def _safe_detail(key: str, value: JSONValue) -> bool:
    if key in _DETAIL_INTEGER_KEYS:
        return _detail_integer(value)
    if key in _DETAIL_NUMBER_KEYS:
        return _detail_number(value)
    if key == "limit_type":
        return value in ("source_pixels", "source_bytes", "execution_bytes", "execution_pixels")
    if key in _DETAIL_IDENTIFIER_KEYS:
        return is_safe_image_detail_identifier(value)
    if key == "allowed_values":
        return (
            isinstance(value, list)
            and 0 < len(value) <= _DETAIL_CHOICE_MAXIMUM
            and all(_detail_choice(entry) for entry in value)
        )
    if key in _DETAIL_INDEX_KEYS:
        return (
            isinstance(value, list)
            and len(value) <= _DETAIL_INDEX_MAXIMUM
            and all(_detail_integer(entry) for entry in value)
        )
    if key in ("allowed_sizes", "expected_targets"):
        fields = _DETAIL_SIZE_KEYS if key == "allowed_sizes" else _DETAIL_TARGET_KEYS
        return (
            isinstance(value, list)
            and 0 < len(value) <= 16
            and all(
                is_json_dict(entry)
                and set(entry) == fields
                and all(_detail_integer(number) for number in entry.values())
                for entry in value
            )
        )
    return key == "cleanup_incomplete" and isinstance(value, bool)


def project_image_failure_details(details: Mapping[str, JSONValue] | None) -> JSONDict | None:
    if not details:
        return None
    projected: JSONDict = {
        key: value for key, value in sorted(details.items()) if _safe_detail(key, value)
    }
    return projected or None


def decode_image_actual_seed(value: JSONValue) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not 1 <= len(value) <= 21:
        raise ValidationError("Actual image seed must be a bounded canonical decimal string.")
    number = coerce_exact_int_or_none(value)
    if number is None or str(number) != value or not -(2**63) <= number < 2**64:
        raise ValidationError("Actual image seed must be a canonical 64-bit decimal string.")
    return value


def require_image_request_seed(value: JSONValue) -> int:
    if isinstance(value, str) and (seed := decode_image_actual_seed(value)) is not None:
        number = int(seed)
        if 0 <= number < 2**63:
            return number
    elif is_non_negative_strict_int(value) and value <= JAVASCRIPT_SAFE_INTEGER_MAX:
        return value
    raise ValidationError(
        "Image seed must be a nonnegative safe JSON integer or a canonical signed 64-bit decimal string."
    )


def decode_image_failure(value: JSONValue) -> ErrorPublicPayload:
    if not is_json_dict(value) or set(value) != {"code", "message", "param", "details"}:
        raise ValidationError("Failed image outcome requires a canonical public error.")
    details = value["details"]
    if details is not None and (
        not is_json_dict(details) or project_image_failure_details(details) != details
    ):
        raise ValidationError("Image failure details contain unsupported or unsafe facts.")
    code = require_non_empty_str(value["code"], label="code", build_error=ValidationError)
    message = require_non_empty_str(value["message"], label="message", build_error=ValidationError)
    parameter = value["param"]
    if (
        len(code) > 128
        or len(message) > 2000
        or (parameter is not None and (not isinstance(parameter, str) or len(parameter) > 128))
    ):
        raise ValidationError("Image failure projection exceeds its field limits.")
    return ErrorPublicPayload(
        code=code,
        message=message,
        param=parameter,
        details=freeze_json_dict(details) if details is not None else None,
    )


def encode_image_failure(value: ErrorPublicPayload) -> JSONDict:
    return {
        "code": value.code,
        "message": value.message,
        "param": value.param,
        "details": project_image_failure_details(value.details),
    }


def require_canonical_image_failure(value: ErrorPublicPayload) -> None:
    if decode_image_failure(encode_image_failure(value)) != value or (
        value.details is not None and not isinstance(value.details, FrozenJsonDict)
    ):
        raise ValidationError("Image failures require a canonical immutable safe public cause.")
