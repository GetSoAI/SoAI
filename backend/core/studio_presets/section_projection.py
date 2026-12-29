"""SoAI - Tolerant stored Studio preset section projection [backend/core/studio_presets/section_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.presets.tolerant_sections import project_tolerant_sections
from core.studio_presets.canonicalization import canonicalize_studio_preset_field
from core.studio_presets.constants import studio_preset_section_fields
from core.types.json import JSONDict, JSONValue

__all__ = ("project_studio_preset_sections",)


def _project_field(section: str, field: str, value: JSONValue) -> tuple[JSONValue, int]:
    try:
        return canonicalize_studio_preset_field(section, field, value), 0
    except (UnicodeError, ValidationError):
        return None, 1


def project_studio_preset_sections(stored: JSONDict) -> tuple[JSONDict, int]:
    return project_tolerant_sections(
        stored,
        section_fields=studio_preset_section_fields,
        project_field=_project_field,
    )
