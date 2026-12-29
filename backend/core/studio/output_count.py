"""SoAI - Counted Studio request totals and output indices [backend/core/studio/output_count.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.media.image_request_errors import build_image_request_validation_error
from core.types.json import JSONValue
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from core.validation.strict_numbers import require_int_in_range_strict

__all__ = ("STUDIO_TOTAL_COUNT_FIELD", "require_studio_total_count", "require_studio_output_index")

STUDIO_TOTAL_COUNT_FIELD = "_studio_total_count"


def require_studio_total_count(value: JSONValue) -> int:
    message = f"Total images must be a whole number from 1 to {JAVASCRIPT_SAFE_INTEGER_MAX}."
    try:
        return require_int_in_range_strict(
            value, minimum=1, maximum=JAVASCRIPT_SAFE_INTEGER_MAX, error_message=message
        )
    except ValidationError as exception:
        raise build_image_request_validation_error(
            message, param="total_count", reason="image_request_field_invalid"
        ) from exception


def require_studio_output_index(value: JSONValue, *, error_message: str) -> int:
    return require_int_in_range_strict(
        value, minimum=0, maximum=JAVASCRIPT_SAFE_INTEGER_MAX - 1, error_message=error_message
    )
