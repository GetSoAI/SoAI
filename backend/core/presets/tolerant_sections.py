"""SoAI - Scope-neutral tolerant stored preset sections projection [backend/core/presets/tolerant_sections.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable, Mapping

from core.types.json import JSONDict, JSONValue

__all__ = ("project_tolerant_sections",)


def _project_section(
    section: str,
    value: JSONValue,
    fields: frozenset[str],
    project_field: Callable[[str, str, JSONValue], tuple[JSONValue, int]],
    finalize_section: Callable[[str, JSONDict], int] | None,
) -> tuple[JSONDict | None, int]:
    if not isinstance(value, Mapping) or not value:
        return None, 1
    projected: JSONDict = {}
    omitted = 0
    for field, field_value in value.items():
        if field not in fields:
            omitted += 1
            continue
        projected_value, field_omitted = project_field(section, field, field_value)
        omitted += field_omitted
        if field_omitted == 0 or projected_value is not None:
            projected[field] = projected_value
    if finalize_section is not None:
        omitted += finalize_section(section, projected)
    return (projected or None), omitted


def project_tolerant_sections(
    stored: JSONDict,
    *,
    section_fields: Callable[[str], frozenset[str] | None],
    project_field: Callable[[str, str, JSONValue], tuple[JSONValue, int]],
    finalize_section: Callable[[str, JSONDict], int] | None = None,
) -> tuple[JSONDict, int]:
    projected: JSONDict = {}
    omitted = 0
    for section, section_value in stored.items():
        fields = section_fields(section)
        if fields is None:
            omitted += 1
            continue
        projected_section, section_omitted = _project_section(
            section, section_value, fields, project_field, finalize_section
        )
        omitted += section_omitted
        if projected_section is not None:
            projected[section] = projected_section
    return projected, omitted
