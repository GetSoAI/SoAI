"""SoAI - Scoped preset repository queue and read orchestration [backend/database/repositories/users/presets.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.presets.identity import (
    canonicalize_preset_name,
    require_preset_id,
    require_preset_revision,
)
from core.presets.sections_serialization import serialize_preset_sections
from core.users.user_id import require_strict_user_id
from database.core.flags import FEATURE_AUTH
from database.repositories.users.domain_event_outbox_dispatch_signal import (
    notify_domain_event_outbox_dispatch_requested,
)
from database.repositories.users.preset_mutations import (
    sync_create_preset,
    sync_delete_preset,
    sync_rename_preset,
    sync_replace_preset,
    sync_reset_presets,
)
from database.repositories.users.preset_rows import list_preset_rows

if TYPE_CHECKING:
    from core.presets.catalog import PresetCatalog
    from core.presets.contracts import PresetListResult, PresetMutationResult, PresetSections
    from database.repositories.dependencies import DatabaseRepositoryDependencies

__all__ = ("DatabasePresets",)


class DatabasePresets:
    def __init__(self, deps: DatabaseRepositoryDependencies, catalog: PresetCatalog) -> None:
        self.core = deps.core
        self._event_bus = deps.event_bus
        self._catalog = catalog

    def _require_user_id(self, user_id: int) -> int:
        self.core.features.ensure_feature_enabled(FEATURE_AUTH)
        return require_strict_user_id(user_id)

    def _serialize_sections(self, sections: PresetSections) -> str:
        return serialize_preset_sections(
            self._catalog.canonicalize_sections(sections), self._catalog
        )

    async def list_presets(self, user_id: int) -> PresetListResult:
        resolved_user_id = self._require_user_id(user_id)
        return await self.core.reader.execute_read(
            list_preset_rows,
            self._catalog,
            user_id=resolved_user_id,
        )

    async def create_preset(
        self,
        *,
        user_id: int,
        name: str,
        sections: PresetSections,
    ) -> PresetMutationResult:
        resolved_user_id = self._require_user_id(user_id)
        canonical_name = canonicalize_preset_name(name)
        sections_json = self._serialize_sections(sections)
        result = await self.core.writer.queue_write_operation(
            sync_create_preset,
            self._catalog,
            resolved_user_id,
            canonical_name,
            sections_json,
        )
        notify_domain_event_outbox_dispatch_requested(self._event_bus)
        return result

    async def rename_preset(
        self,
        *,
        user_id: int,
        preset_id: str,
        expected_revision: int,
        name: str,
    ) -> PresetMutationResult:
        resolved_user_id = self._require_user_id(user_id)
        result = await self.core.writer.queue_write_operation(
            sync_rename_preset,
            self._catalog,
            resolved_user_id,
            require_preset_id(preset_id),
            require_preset_revision(expected_revision),
            canonicalize_preset_name(name),
        )
        notify_domain_event_outbox_dispatch_requested(self._event_bus)
        return result

    async def replace_preset(
        self,
        *,
        user_id: int,
        preset_id: str,
        expected_revision: int,
        name: str,
        sections: PresetSections,
    ) -> PresetMutationResult:
        resolved_user_id = self._require_user_id(user_id)
        result = await self.core.writer.queue_write_operation(
            sync_replace_preset,
            self._catalog,
            resolved_user_id,
            require_preset_id(preset_id),
            require_preset_revision(expected_revision),
            canonicalize_preset_name(name),
            self._serialize_sections(sections),
        )
        notify_domain_event_outbox_dispatch_requested(self._event_bus)
        return result

    async def delete_preset(
        self,
        *,
        user_id: int,
        preset_id: str,
        expected_revision: int,
    ) -> PresetMutationResult:
        resolved_user_id = self._require_user_id(user_id)
        result = await self.core.writer.queue_write_operation(
            sync_delete_preset,
            self._catalog,
            resolved_user_id,
            require_preset_id(preset_id),
            require_preset_revision(expected_revision),
        )
        notify_domain_event_outbox_dispatch_requested(self._event_bus)
        return result

    async def reset_presets(self, user_id: int) -> int:
        resolved_user_id = self._require_user_id(user_id)
        result = await self.core.writer.queue_write_operation(
            sync_reset_presets,
            self._catalog,
            resolved_user_id,
        )
        notify_domain_event_outbox_dispatch_requested(self._event_bus)
        return result
