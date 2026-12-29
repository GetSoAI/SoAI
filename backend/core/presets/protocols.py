"""SoAI - Preset repository protocol [backend/core/presets/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from core.presets.contracts import PresetListResult, PresetMutationResult, PresetSections

__all__ = ("PresetRepositoryProtocol",)


class PresetRepositoryProtocol(Protocol):
    async def list_presets(self, user_id: int) -> PresetListResult: ...

    async def create_preset(
        self,
        *,
        user_id: int,
        name: str,
        sections: PresetSections,
    ) -> PresetMutationResult: ...

    async def rename_preset(
        self,
        *,
        user_id: int,
        preset_id: str,
        expected_revision: int,
        name: str,
    ) -> PresetMutationResult: ...

    async def replace_preset(
        self,
        *,
        user_id: int,
        preset_id: str,
        expected_revision: int,
        name: str,
        sections: PresetSections,
    ) -> PresetMutationResult: ...

    async def delete_preset(
        self,
        *,
        user_id: int,
        preset_id: str,
        expected_revision: int,
    ) -> PresetMutationResult: ...

    async def reset_presets(self, user_id: int) -> int: ...
