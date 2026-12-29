"""SoAI - Timeline tool-result preview omission markers [backend/core/assistant_timeline/tool_result_preview_markers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.types.json import JSONValue
from core.validation.integers import is_non_negative_strict_int

__all__ = (
    "PREVIEW_LIMIT_REASONS",
    "PREVIEW_MAPPING_MARKER_FIELDS",
    "PREVIEW_OMISSION_REASON_FIELD",
    "PREVIEW_OMITTED_FIELD",
    "PREVIEW_OMITTED_FIELDS_FIELD",
    "PREVIEW_REASON_MAX_DEPTH_EXCEEDED",
    "PREVIEW_REASON_MAX_MAPPING_KEYS_EXCEEDED",
    "PREVIEW_REASON_MAX_SEQUENCE_ITEMS_EXCEEDED",
    "PREVIEW_REASON_SERIALIZED_PREVIEW_TOO_LARGE",
    "PREVIEW_SEQUENCE_LIMIT_REASONS",
    "PREVIEW_TOTAL_CHARS_FIELD",
    "build_preview_limit_record",
    "read_mapping_omitted_field_count",
    "read_preview_limit_count",
    "resolve_preview_field_group",
)

PREVIEW_OMITTED_FIELD = "preview_omitted"
PREVIEW_OMISSION_REASON_FIELD = "preview_omission_reason"
PREVIEW_OMITTED_FIELDS_FIELD = "preview_omitted_fields"
PREVIEW_TOTAL_CHARS_FIELD = "preview_total_chars"
_PREVIEW_TOTAL_COUNT_FIELD = "preview_total_count"
PREVIEW_REASON_MAX_DEPTH_EXCEEDED = "max_depth_exceeded"
PREVIEW_REASON_MAX_MAPPING_KEYS_EXCEEDED = "max_mapping_keys_exceeded"
PREVIEW_REASON_MAX_SEQUENCE_ITEMS_EXCEEDED = "max_sequence_items_exceeded"
PREVIEW_REASON_SERIALIZED_PREVIEW_TOO_LARGE = "serialized_preview_too_large"
PREVIEW_LIMIT_REASONS: frozenset[str] = frozenset(
    (
        PREVIEW_REASON_MAX_DEPTH_EXCEEDED,
        PREVIEW_REASON_MAX_SEQUENCE_ITEMS_EXCEEDED,
        PREVIEW_REASON_SERIALIZED_PREVIEW_TOO_LARGE,
    ),
)
PREVIEW_SEQUENCE_LIMIT_REASONS: frozenset[str] = frozenset(
    (PREVIEW_REASON_MAX_SEQUENCE_ITEMS_EXCEEDED,),
)
PREVIEW_MAPPING_MARKER_FIELDS: frozenset[str] = frozenset(
    (PREVIEW_OMITTED_FIELDS_FIELD, PREVIEW_OMISSION_REASON_FIELD),
)
_LIMIT_RECORD_FIELDS: frozenset[str] = frozenset(
    (PREVIEW_OMITTED_FIELD, PREVIEW_OMISSION_REASON_FIELD, _PREVIEW_TOTAL_COUNT_FIELD),
)
_PREVIEW_SIBLING_FIELD_SUFFIXES = (
    "_is_truncated",
    "_total_chars",
    "_truncated_chars",
    "_omission_reason",
    "_omitted",
)
_BINARY_FIELD_SUFFIX = "_base64"


def build_preview_limit_record(reason: str, total_count: int) -> dict[str, JSONValue]:
    return {
        PREVIEW_OMITTED_FIELD: True,
        PREVIEW_OMISSION_REASON_FIELD: reason,
        _PREVIEW_TOTAL_COUNT_FIELD: total_count,
    }


def read_preview_limit_count(value: JSONValue, reasons: frozenset[str]) -> int | None:
    if not isinstance(value, dict) or frozenset(value) != _LIMIT_RECORD_FIELDS:
        return None
    if value[PREVIEW_OMITTED_FIELD] is not True:
        return None
    reason = value[PREVIEW_OMISSION_REASON_FIELD]
    if not isinstance(reason, str) or reason not in reasons:
        return None
    total_count = value[_PREVIEW_TOTAL_COUNT_FIELD]
    if not is_non_negative_strict_int(total_count):
        return None
    return total_count


def read_mapping_omitted_field_count(value: Mapping[str, JSONValue]) -> int | None:
    if value.get(PREVIEW_OMISSION_REASON_FIELD) != PREVIEW_REASON_MAX_MAPPING_KEYS_EXCEEDED:
        return None
    omitted_fields = value.get(PREVIEW_OMITTED_FIELDS_FIELD)
    if not is_non_negative_strict_int(omitted_fields):
        return None
    return omitted_fields


def resolve_preview_field_group(field_name: str, value: Mapping[str, JSONValue]) -> str:
    for suffix in _PREVIEW_SIBLING_FIELD_SUFFIXES:
        if not field_name.endswith(suffix):
            continue
        base_name = field_name[: -len(suffix)]
        if base_name and (base_name in value or base_name.lower().endswith(_BINARY_FIELD_SUFFIX)):
            return base_name
    return field_name
