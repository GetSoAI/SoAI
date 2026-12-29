"""SoAI - Authenticated chat preset API routes [backend/features/api/routes/webui/chat_preset_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.chat_presets.catalog import chat_preset_catalog
from features.api.presets.preset_routes import register_preset_library_routes

if TYPE_CHECKING:
    from core.presets.protocols import PresetRepositoryProtocol
    from features.api.runtime.container.api_routers import ApiRouters
    from features.api.runtime.context import ApiContext

__all__ = ("register_routes",)


def _resolve_repository(api_context: ApiContext) -> PresetRepositoryProtocol:
    return api_context.dependencies.database_chat_presets


def register_routes(routers: ApiRouters) -> None:
    register_preset_library_routes(
        routers.webui,
        path="/chat/presets",
        catalog=chat_preset_catalog(),
        resolve_repository=_resolve_repository,
        dependencies=(),
        audit_prefix="CHAT_PRESET",
    )
