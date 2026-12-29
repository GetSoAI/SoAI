"""SoAI - Chat preset catalog [backend/core/chat_presets/catalog.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import cache
from types import MappingProxyType

from core.chat_presets.canonicalization import canonicalize_chat_preset_sections
from core.chat_presets.constants import CHAT_PRESET_MAX_SECTIONS_JSON_BYTES
from core.chat_presets.section_projection import project_chat_preset_sections
from core.presets.catalog import PresetCatalog

__all__ = ("chat_preset_catalog",)


@cache
def chat_preset_catalog() -> PresetCatalog:
    return PresetCatalog(
        scope="chat",
        label="chat preset",
        library_event_type="ChatPresetLibraryChangedEvent",
        max_sections_json_bytes=CHAT_PRESET_MAX_SECTIONS_JSON_BYTES,
        canonicalize_sections=canonicalize_chat_preset_sections,
        project_sections=project_chat_preset_sections,
        error_codes=MappingProxyType(
            {
                "name_conflict": "chat_preset_name_conflict",
                "revision_conflict": "chat_preset_revision_conflict",
                "revision_exhausted": "chat_preset_revision_exhausted",
                "limit_reached": "chat_preset_limit_reached",
                "corrupt_record": "chat_preset_corrupt_record",
            }
        ),
    )
