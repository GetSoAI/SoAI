"""SoAI - Central JSON parsing helpers [backend/core/serialization/json_parsing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.serialization.json import normalize_for_json
from core.serialization.json_numbers import JSONDecimalNumber
from core.serialization.strict_json import (
    StrictJSONDuplicateKeyError,
    StrictJSONNonFiniteError,
    decode_strict_json,
)
from core.types.json_value import coerce_str_list, is_json_value

if TYPE_CHECKING:
    from core.serialization.strict_json import (
        StrictJSONIntegerParser,
        StrictJSONIntegerTokenScope,
        StrictJSONUniqueKeyObjects,
    )
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "MAX_JSON_NESTING_DEPTH",
    "StrictJSONDuplicateKeyError",
    "StrictJSONNonFiniteError",
    "parse_json_dict",
    "parse_json_dict_with_messages",
    "parse_native_json_preserving_decimal_tokens",
    "parse_json_str_list",
    "parse_json_value",
    "parse_json_value_or_none",
    "parse_strict_json",
    "parse_optional_json_dict",
)

MAX_JSON_NESTING_DEPTH = 64


def parse_native_json_preserving_decimal_tokens(raw: str | bytes) -> JSONValue:
    parsed: JSONValue = json.loads(raw, parse_float=JSONDecimalNumber)
    return parsed


def parse_strict_json(
    raw: str | bytes,
    *,
    field: str = "json",
    max_depth: int | None = None,
    strict_utf8: bool = False,
    reject_duplicate_keys: bool = False,
    unique_key_objects: StrictJSONUniqueKeyObjects | None = None,
    preserve_decimal_tokens: bool = False,
    integer_parser: StrictJSONIntegerParser | None = None,
    max_integer_token_digits: int | None = None,
    max_integer_tokens: int = 0,
    integer_token_scope: StrictJSONIntegerTokenScope | None = None,
) -> JSONValue:
    return decode_strict_json(
        raw,
        decoder=json.loads,
        field=field,
        max_depth=max_depth,
        strict_utf8=strict_utf8,
        reject_duplicate_keys=reject_duplicate_keys,
        unique_key_objects=unique_key_objects,
        preserve_decimal_tokens=preserve_decimal_tokens,
        integer_parser=integer_parser,
        max_integer_token_digits=max_integer_token_digits,
        max_integer_tokens=max_integer_tokens,
        integer_token_scope=integer_token_scope,
    )


def parse_json_value(
    raw: str | bytes,
    *,
    field: str = "json",
    max_depth: int | None = None,
    strict_utf8: bool = False,
    reject_duplicate_keys: bool = False,
    unique_key_objects: StrictJSONUniqueKeyObjects | None = None,
    preserve_decimal_tokens: bool = False,
    integer_parser: StrictJSONIntegerParser | None = None,
    max_integer_token_digits: int | None = None,
    max_integer_tokens: int = 0,
) -> JSONValue:
    normalized_field = str(field or "").strip() or "json"
    try:
        parsed = parse_strict_json(
            raw,
            field=normalized_field,
            max_depth=max_depth,
            strict_utf8=strict_utf8,
            reject_duplicate_keys=reject_duplicate_keys,
            unique_key_objects=unique_key_objects,
            preserve_decimal_tokens=preserve_decimal_tokens,
            integer_parser=integer_parser,
            max_integer_token_digits=max_integer_token_digits,
            max_integer_tokens=max_integer_tokens,
        )
    except ValueError as exception:
        raise ValidationError(
            f"Failed to parse {normalized_field} as JSON: {type(exception).__name__}: {exception}",
        ) from exception
    normalized = normalize_for_json(parsed)
    if normalized is None or is_json_value(normalized):
        return normalized
    raise ValidationError(f"{normalized_field} must be JSON-compatible.")


def parse_json_value_or_none(raw: str | bytes | None, *, field: str = "json") -> JSONValue | None:
    if raw is None:
        return None
    normalized = raw.strip()
    if not normalized:
        return None
    try:
        return parse_json_value(normalized, field=field)
    except ValidationError:
        return None


def parse_json_dict(
    raw: str | bytes,
    *,
    field: str = "json",
    reject_duplicate_keys: bool = False,
) -> JSONDict:
    parsed = parse_json_value(
        raw,
        field=field,
        reject_duplicate_keys=reject_duplicate_keys,
    )
    if isinstance(parsed, dict):
        return parsed
    raise ValidationError(f"{field} must be a JSON object.")


def parse_json_dict_with_messages(
    raw: str | bytes,
    *,
    field: str,
    invalid_object_message: str,
    invalid_json_message: str | None = None,
) -> JSONDict:
    try:
        parsed = parse_json_value(raw, field=field)
    except ValidationError as exception:
        if invalid_json_message is None:
            raise
        raise ValidationError(invalid_json_message) from exception
    if not isinstance(parsed, dict):
        raise ValidationError(invalid_object_message)
    return parsed


def parse_json_str_list(
    raw: str | bytes,
    *,
    field: str = "json",
    strip_items: bool = False,
    drop_empty: bool = False,
) -> list[str]:
    parsed = parse_json_value(raw, field=field)
    normalized = coerce_str_list(parsed, strip_items=strip_items, drop_empty=drop_empty)
    if normalized is None:
        raise ValidationError(f"{field} must be a JSON array of strings.")
    return normalized


def parse_optional_json_dict(raw: str | bytes | None, *, field: str = "json") -> JSONDict | None:
    if raw is None:
        return None
    return parse_json_dict(raw, field=field)
