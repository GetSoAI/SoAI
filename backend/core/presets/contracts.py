"""SoAI - Preset V1 JSON contracts [backend/core/presets/contracts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from typing import Literal

    from core.types.json import JSONDict

    type PresetScope = Literal["chat", "studio"]
    type PresetSections = JSONDict
    type PresetErrorStatus = Literal[
        "name_conflict",
        "revision_conflict",
        "revision_exhausted",
        "limit_reached",
        "corrupt_record",
    ]
    type PresetMutationStatus = Literal[
        "success",
        "not_found",
        "name_conflict",
        "revision_conflict",
        "revision_exhausted",
        "limit_reached",
        "corrupt_record",
    ]

__all__ = (
    "PresetListResult",
    "PresetMutationResult",
    "PresetProjectedRecord",
)


class PresetProjectedRecord(TypedDict):
    id: str
    name: str
    sections: PresetSections
    revision: int
    created_at_ms: int
    modified_at_ms: int
    omitted_settings_count: int
    applicable: bool


class PresetMutationResult(TypedDict):
    status: PresetMutationStatus
    preset: PresetProjectedRecord | None


class PresetListResult(TypedDict):
    presets: list[PresetProjectedRecord]
    structurally_invalid_count: int
