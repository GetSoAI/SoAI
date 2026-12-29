"""SoAI - Agent runtime message projection protocol [backend/features/agent/runtime/internal_protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from core.orchestrator.types import MCPToolContext
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict, JSONValue

__all__ = ("ProviderMessageProjector",)


class ProviderMessageProjector(Protocol):
    async def __call__(
        self,
        messages: list[JSONDict],
        *,
        tool_context: MCPToolContext | None = None,
        workspace_path: str | None = None,
        tool_choice: JSONValue = None,
        request_context: RequestContext | None = None,
    ) -> list[JSONDict]: ...
