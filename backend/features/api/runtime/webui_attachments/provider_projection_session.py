"""SoAI - Turn-scoped attachment projection session [backend/features/api/runtime/webui_attachments/provider_projection_session.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from core.attachments.attachment_parse_classification import (
    ATTACHMENT_PARSE_CONTEXT_REASON,
    AttachmentParseOutcome,
    classify_attachment_snapshot_for_provider,
)
from core.runtime.request_context import create_system_context
from core.users.ocr_preferences import resolve_user_ocr_language
from features.agent.runtime.model_tool_calling import model_supports_vision_input
from features.api.runtime.webui_attachments.provider_video_budget import (
    record_provider_video_image_authority,
)
from features.api.runtime.webui_attachments.provider_video_projection import (
    ProviderVideoProjection,
    project_video_snapshot_for_provider,
)
from features.api.runtime.webui_attachments.provider_video_settings import (
    ProviderVideoSettings,
    read_provider_video_settings,
)

if TYPE_CHECKING:
    from core.attachments.attachment_descriptor_snapshot import AttachmentDescriptorSnapshot
    from core.runtime.request_context import RequestContext
    from features.api.runtime.container.types import ApiDependencies
    from features.api.runtime.webui_attachments.provider_video_budget import (
        ProviderVideoAllocation,
    )

__all__ = ("ProviderAttachmentProjectionSession",)


class ProviderAttachmentProjectionSession:
    def __init__(
        self,
        *,
        dependencies: ApiDependencies,
        model_id: str | None,
    ) -> None:
        self.dependencies = dependencies
        self.model_id = model_id
        self.video_settings: ProviderVideoSettings = read_provider_video_settings(
            dependencies.config,
        )
        self._vision_lock = asyncio.Lock()
        self._vision_supported: bool | None = None
        self._video_lock = asyncio.Lock()
        self._video_cache: dict[str, ProviderVideoProjection] = {}
        self._linked_video_parse_lock = asyncio.Lock()
        self._linked_video_parse_cache: dict[str, AttachmentParseOutcome] = {}

    async def vision_supported(self) -> bool:
        async with self._vision_lock:
            if self._vision_supported is not None:
                return self._vision_supported
            supported = (
                False
                if self.model_id is None
                else await model_supports_vision_input(
                    self.dependencies,
                    self.model_id,
                )
            )
            self._vision_supported = supported
            return supported

    async def classify_snapshot(
        self,
        *,
        user_id: int,
        snapshot: AttachmentDescriptorSnapshot,
        filename: str,
        mime_type: str,
        max_chars: int,
        parse_timeout_sec: float,
        allow_image_input: bool = True,
    ) -> AttachmentParseOutcome:
        return await classify_attachment_snapshot_for_provider(
            ocr_language=await resolve_user_ocr_language(self.dependencies.database_users, user_id),
            request_context=create_system_context(ATTACHMENT_PARSE_CONTEXT_REASON, user_id=user_id),
            document_reader=self.dependencies.document_reader,
            parser_registry_factory=self.dependencies.parser_registry_factory,
            snapshot=snapshot,
            filename=filename,
            mime_type=mime_type,
            max_chars=max_chars,
            parse_timeout_sec=parse_timeout_sec,
            allow_image_input=allow_image_input,
        )

    async def project_video(
        self,
        *,
        content_identity: str,
        source_path: str,
        allocation: ProviderVideoAllocation,
        request_context: RequestContext | None = None,
    ) -> ProviderVideoProjection:
        cache_key = (
            f"{content_identity}:"
            f"{allocation.maximum_frames}:"
            f"{allocation.maximum_encoded_chars}:"
            f"{self.video_settings.signature}"
        )
        async with self._video_lock:
            cached = self._video_cache.get(cache_key)
            if cached is None:
                cached = await project_video_snapshot_for_provider(
                    source_path=source_path,
                    allocation=allocation,
                    settings=self.video_settings,
                    config=self.dependencies.config,
                    storage_manager=self.dependencies.storage_manager,
                    semaphore=self.dependencies.provider_video_projection_semaphore,
                    pool=self.dependencies.file_content_pool,
                )
                self._video_cache[cache_key] = cached
            projected = cached.copy()
            record_provider_video_image_authority(request_context, projected.image_authority)
            return projected

    async def classify_linked_video(
        self,
        *,
        content_identity: str,
        classify: Callable[[], Awaitable[AttachmentParseOutcome]],
    ) -> AttachmentParseOutcome:
        async with self._linked_video_parse_lock:
            cached = self._linked_video_parse_cache.get(content_identity)
            if cached is not None:
                return cached
            outcome = await classify()
            self._linked_video_parse_cache[content_identity] = outcome
            return outcome
