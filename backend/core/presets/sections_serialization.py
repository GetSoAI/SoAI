"""SoAI - Bounded stable preset sections serialization [backend/core/presets/sections_serialization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import PayloadTooLargeError
from core.serialization.json import serialize_json_compact_stable_strict

if TYPE_CHECKING:
    from core.presets.catalog import PresetCatalog
    from core.presets.contracts import PresetSections

__all__ = ("serialize_preset_sections",)


def serialize_preset_sections(sections: PresetSections, catalog: PresetCatalog) -> str:
    serialized = serialize_json_compact_stable_strict(sections)
    if len(serialized.encode("utf-8")) > catalog.max_sections_json_bytes:
        raise PayloadTooLargeError(catalog.sections_limit_message)
    return serialized
