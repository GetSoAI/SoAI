"""SoAI - Scope-specific preset catalog contract [backend/core/presets/catalog.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from typing import Literal

    from core.presets.contracts import PresetErrorStatus, PresetScope, PresetSections
    from core.types.json import JSONDict

__all__ = ("PresetCatalog",)

_BYTES_PER_KIB = 1024


@dataclass(frozen=True, slots=True)
class PresetCatalog:
    scope: PresetScope
    label: str
    library_event_type: Literal["ChatPresetLibraryChangedEvent", "StudioPresetLibraryChangedEvent"]
    max_sections_json_bytes: int
    canonicalize_sections: Callable[[JSONDict], PresetSections]
    project_sections: Callable[[JSONDict], tuple[JSONDict, int]]
    error_codes: Mapping[PresetErrorStatus, str]

    @property
    def capitalized_label(self) -> str:
        return self.label.capitalize()

    @property
    def sections_limit_message(self) -> str:
        return (
            f"{self.capitalized_label} sections exceed the "
            f"{self.max_sections_json_bytes // _BYTES_PER_KIB} KiB limit."
        )
