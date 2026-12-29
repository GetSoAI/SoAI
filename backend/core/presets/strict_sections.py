"""SoAI - Scope-neutral strict preset sections canonicalization [backend/core/presets/strict_sections.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.types.json import JSONDict, JSONValue, is_json_value

if TYPE_CHECKING:
    from core.presets.contracts import PresetSections

__all__ = ("canonicalize_strict_sections",)


def _canonical_section(
    section: str,
    value: JSONValue,
    fields: frozenset[str],
    *,
    label: str,
    canonicalize_field: Callable[[str, str, JSONValue], JSONValue],
    validate_section: Callable[[str, JSONDict], None] | None,
) -> JSONDict:
    if not isinstance(value, Mapping) or not value:
        raise ValidationError(f"{label} section {section} must be a non-empty object.")
    if set(value).difference(fields):
        raise ValidationError(f"{label} section {section} contains unsupported fields.")
    canonical = {
        field: canonicalize_field(section, field, field_value)
        for field, field_value in value.items()
    }
    if validate_section is not None:
        validate_section(section, canonical)
    return canonical


def canonicalize_strict_sections(
    value: JSONValue,
    *,
    label: str,
    section_fields: Callable[[str], frozenset[str] | None],
    canonicalize_field: Callable[[str, str, JSONValue], JSONValue],
    validate_section: Callable[[str, JSONDict], None] | None = None,
) -> PresetSections:
    if not isinstance(value, Mapping) or not value:
        raise ValidationError(f"{label} sections must be a non-empty object.")
    resolved_fields: dict[str, frozenset[str]] = {}
    for section in value:
        fields = section_fields(section)
        if fields is None:
            raise ValidationError(f"{label} sections contain unsupported sections.")
        resolved_fields[section] = fields
    canonical: PresetSections = {}
    for section, section_value in value.items():
        projected = _canonical_section(
            section,
            section_value,
            resolved_fields[section],
            label=label,
            canonicalize_field=canonicalize_field,
            validate_section=validate_section,
        )
        if not is_json_value(projected):
            raise ValidationError(f"{label} sections must be JSON-compatible.")
        canonical[section] = projected
    return canonical
