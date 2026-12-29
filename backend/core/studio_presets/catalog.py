"""SoAI - Studio preset catalog [backend/core/studio_presets/catalog.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import cache
from types import MappingProxyType

from core.presets.catalog import PresetCatalog
from core.studio_presets.canonicalization import canonicalize_studio_preset_sections
from core.studio_presets.constants import STUDIO_PRESET_MAX_SECTIONS_JSON_BYTES
from core.studio_presets.section_projection import project_studio_preset_sections

__all__ = ("studio_preset_catalog",)


@cache
def studio_preset_catalog() -> PresetCatalog:
    return PresetCatalog(
        scope="studio",
        label="studio preset",
        library_event_type="StudioPresetLibraryChangedEvent",
        max_sections_json_bytes=STUDIO_PRESET_MAX_SECTIONS_JSON_BYTES,
        canonicalize_sections=canonicalize_studio_preset_sections,
        project_sections=project_studio_preset_sections,
        error_codes=MappingProxyType(
            {
                "name_conflict": "studio_preset_name_conflict",
                "revision_conflict": "studio_preset_revision_conflict",
                "revision_exhausted": "studio_preset_revision_exhausted",
                "limit_reached": "studio_preset_limit_reached",
                "corrupt_record": "studio_preset_corrupt_record",
            }
        ),
    )
