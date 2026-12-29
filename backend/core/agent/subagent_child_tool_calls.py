"""SoAI - Subagent background child tool-call identity [backend/core/agent/subagent_child_tool_calls.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.agent.turn_scope_values import TURN_SCOPE_SUBAGENT

if TYPE_CHECKING:
    from core.runtime.request_context import RequestContext
    from core.tool_calls.current_tool_call import CurrentToolCallIdentity
    from core.types.json import JSONValue

__all__ = (
    "SubagentBackgroundChildUpdate",
    "SubagentChildToolCallTarget",
    "SubagentParentToolCallKey",
    "resolve_subagent_child_tool_call_target",
)


@dataclass(frozen=True, slots=True)
class SubagentParentToolCallKey:

    conv_id: str
    assistant_turn_at_ms: int
    model_variant_index: int
    parent_call_id: str


@dataclass(frozen=True, slots=True)
class SubagentChildToolCallTarget:
    parent: SubagentParentToolCallKey
    user_id: int
    child_call_id: str


@dataclass(frozen=True, slots=True)
class SubagentBackgroundChildUpdate:
    owner_task_id: str
    status: str
    duration_ms: int
    error_message: str | None
    result_payload: JSONValue | None


def resolve_subagent_child_tool_call_target(
    request_context: RequestContext | None,
    identity: CurrentToolCallIdentity,
) -> SubagentChildToolCallTarget | None:
    if request_context is None or request_context.agent_turn_scope != TURN_SCOPE_SUBAGENT:
        return None
    parent_call_id = (request_context.agent_parent_tool_call_id or "").strip()
    if not parent_call_id:
        return None
    return SubagentChildToolCallTarget(
        parent=SubagentParentToolCallKey(
            conv_id=identity.conv_id,
            assistant_turn_at_ms=identity.assistant_turn_at_ms,
            model_variant_index=identity.model_variant_index,
            parent_call_id=parent_call_id,
        ),
        user_id=identity.user_id,
        child_call_id=identity.call_id,
    )
