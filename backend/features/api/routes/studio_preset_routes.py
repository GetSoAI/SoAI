"""SoAI - Authenticated Studio preset API routes [backend/features/api/routes/studio_preset_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import Depends

from core.state.access import AccessAction
from core.studio.account_access import STUDIO_READ_ACTIONS
from core.studio_presets.catalog import studio_preset_catalog
from features.api.middleware.acl_enforcement import require_actions
from features.api.presets.preset_routes import register_preset_library_routes

if TYPE_CHECKING:
    from core.presets.protocols import PresetRepositoryProtocol
    from features.api.runtime.container.api_routers import ApiRouters
    from features.api.runtime.context import ApiContext

__all__ = ("register_routes",)


def _resolve_repository(api_context: ApiContext) -> PresetRepositoryProtocol:
    return api_context.dependencies.database_studio_presets


def register_routes(routers: ApiRouters) -> None:
    register_preset_library_routes(
        routers.studio,
        path="/presets",
        catalog=studio_preset_catalog(),
        resolve_repository=_resolve_repository,
        dependencies=(Depends(require_actions(AccessAction.AUTH_COOKIE, *STUDIO_READ_ACTIONS)),),
        audit_prefix="STUDIO_PRESET",
    )
