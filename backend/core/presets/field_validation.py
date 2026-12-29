"""SoAI - Shared strict preset field validators [backend/core/presets/field_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math

from core.errors.exceptions import ValidationError
from core.presets.text_canonicalization import require_unicode_scalar_text
from core.types.json import JSONValue
from core.validation.integers import is_strict_int

__all__ = (
    "enum_or_null",
    "finite_number",
    "require_enum",
    "strict_bool",
    "strict_int",
)


def strict_bool(value: JSONValue, *, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValidationError(f"{field} must be a boolean.")
    return value


def strict_int(
    value: JSONValue,
    *,
    field: str,
    minimum: int,
    maximum: int,
    nullable: bool = False,
) -> int | None:
    if value is None and nullable:
        return None
    if not is_strict_int(value):
        expected = "an integer or null" if nullable else "an integer"
        raise ValidationError(f"{field} must be {expected}.")
    if value < minimum or value > maximum:
        raise ValidationError(f"{field} must be between {minimum} and {maximum}.")
    return value


def finite_number(value: JSONValue, *, field: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationError(f"{field} must be a finite number.")
    normalized = float(value)
    if not math.isfinite(normalized) or normalized < minimum or normalized > maximum:
        raise ValidationError(f"{field} must be between {minimum} and {maximum}.")
    return 0.0 if normalized == 0.0 else normalized


def enum_or_null(
    value: JSONValue,
    *,
    field: str,
    allowed: frozenset[str],
) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value not in allowed:
        raise ValidationError(f"{field} has an invalid value.")
    require_unicode_scalar_text(value, field=field)
    return value


def require_enum(value: JSONValue, *, field: str, allowed: frozenset[str]) -> str:
    result = enum_or_null(value, field=field, allowed=allowed)
    if result is None:
        raise ValidationError(f"{field} must not be null.")
    return result
