"""SoAI - Agentic request message source contract [backend/features/agent/runtime/request_message_source.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.types.json_value import copy_json_dict_list

if TYPE_CHECKING:
    from core.conversations.assistant_turn_variant_identity import AssistantTurnVariantIdentity
    from core.orchestrator.types import MCPToolContext
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict, JSONValue
    from features.agent.runtime.internal_protocols import ProviderMessageProjector

__all__ = ("AgenticRequestMessageSource",)


@dataclass(frozen=True, slots=True)
class AgenticRequestMessageSource:
    canonical_messages: list[JSONDict]
    active_turn_identity: AssistantTurnVariantIdentity | None = None
    provider_projector: ProviderMessageProjector | None = None

    async def build_provider_messages(
        self,
        boundary_applied_messages: list[JSONDict],
        *,
        tool_context: MCPToolContext | None = None,
        workspace_path: str | None = None,
        tool_choice: JSONValue = None,
        request_context: RequestContext | None = None,
    ) -> list[JSONDict]:
        source_messages = copy_json_dict_list(boundary_applied_messages)
        if self.provider_projector is None:
            return source_messages
        projected_messages = await self.provider_projector(
            source_messages,
            tool_context=tool_context,
            workspace_path=workspace_path,
            tool_choice=tool_choice,
            request_context=request_context,
        )
        return copy_json_dict_list(projected_messages)
