"""SoAI - WebUI attachment provider projection context [backend/features/api/runtime/webui_attachments/projection_context.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.media.vision_animation_budget import VisionAnimationBudget
    from core.runtime.request_context import RequestContext
    from features.api.runtime.container.types import ApiDependencies
    from features.api.runtime.webui_attachments.provider_projection_session import (
        ProviderAttachmentProjectionSession,
    )
    from features.api.runtime.webui_attachments.provider_video_budget import (
        ProviderVideoAllocation,
        ProviderVideoPosition,
    )

__all__ = ("SoaiPathToolAccess", "WebuiAttachmentProjectionContext")


@dataclass(frozen=True, slots=True)
class SoaiPathToolAccess:
    workspace_path: str
    tool_names: frozenset[str]
    document_extensions: frozenset[str]


@dataclass(frozen=True, slots=True)
class WebuiAttachmentProjectionContext:
    dependencies: ApiDependencies
    conv_id: str
    user_id: int
    vision_supported: bool
    soai_path_tool_access: SoaiPathToolAccess | None
    storage_root: str
    provider_text_char_budget: int
    video_session: ProviderAttachmentProjectionSession
    video_allocations: dict[ProviderVideoPosition, ProviderVideoAllocation]
    animation_budget: VisionAnimationBudget
    request_context: RequestContext | None = None
