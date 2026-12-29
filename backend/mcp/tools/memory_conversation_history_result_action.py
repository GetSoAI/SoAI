"""SoAI - Retained agent result pages [backend/mcp/tools/memory_conversation_history_result_action.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.skills.execution_policy import skill_tool_is_permitted
from core.state.access import AccessAction
from core.tool_calls.status_values import TOOL_CALL_STATUS_COMPLETED
from core.tool_calls.tool_result_omission import can_read_retained_result
from core.tool_calls.tool_result_prompt_primitives import safe_json_dumps
from core.tool_calls.tool_result_prompt_shaping import serialize_retained_prompt_result
from core.tool_calls.visibility import should_persist_visible_tool_call_rows
from core.validation.integers import is_non_negative_strict_int
from mcp.tools.access_control import require_tool_action
from mcp.tools.argument_fields import reject_unexpected_parameters, require_non_empty_string
from mcp.tools.error import MCPToolError
from mcp.tools.memory_conversation_history_contracts import require_database_conversations

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("action_tool_result",)

_UNAVAILABLE = "No authorized retained result for that call in this agent turn."


def _page(result: JSONValue, offset: int, budget: int) -> JSONDict:
    serialized = serialize_retained_prompt_result(result)
    if offset >= len(serialized):
        raise MCPToolError(-32602, "Use the previous next_offset or start at offset zero.")
    length = min(len(serialized) - offset, budget * 9 // 10)
    while length:
        end = offset + length
        page: JSONDict = {
            "action": "tool_result",
            "content": serialized[offset:end],
            "offset": offset,
            "next_offset": end if end < len(serialized) else None,
        }
        size = len(safe_json_dumps(page))
        if size <= budget:
            return page
        length = min(length - 1, length * budget // size)
    raise MCPToolError(-32603, "The result page does not fit the configured tool budget.")


async def action_tool_result(
    utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict, *, user_id: int, conv_id: str
) -> JSONDict:
    reject_unexpected_parameters(arguments, {"action", "iteration_index", "tool_call_id", "offset"})
    call_id = require_non_empty_string(arguments.get("tool_call_id"), key="tool_call_id")
    iteration = arguments.get("iteration_index")
    offset = arguments.get("offset", 0)
    if not is_non_negative_strict_int(iteration) or not is_non_negative_strict_int(offset):
        raise MCPToolError(-32602, "iteration_index and offset must be non-negative integers.")
    authenticated = await require_tool_action(
        utility_tools, action=AccessAction.MCP_USE, tool_name="memory_conversation_history"
    )
    request = utility_tools.active_request_context.get(None)
    identity = utility_tools.active_tool_call_context.get(None)
    if authenticated != user_id or request is None or identity is None:
        raise MCPToolError(-32602, _UNAVAILABLE)
    context = request.mcp_tool_context
    if context is None or not should_persist_visible_tool_call_rows(request):
        raise MCPToolError(-32602, _UNAVAILABLE)
    owner = (user_id, conv_id)
    if (identity.user_id, identity.conv_id) != owner or (context.user_id, context.conv_id) != owner:
        raise MCPToolError(-32602, _UNAVAILABLE)
    if (
        not identity.turn_id
        or identity.turn_id != request.agent_turn_id
        or identity.iteration_index is None
        or iteration >= identity.iteration_index
    ):
        raise MCPToolError(-32602, _UNAVAILABLE)
    conversation = await require_database_conversations(utility_tools).get_conversation(
        conv_id, user_id
    )
    if conversation is None:
        raise MCPToolError(-32602, _UNAVAILABLE)
    row = await utility_tools.database_tool_calls.get_tool_call_for_agent_lineage(
        conv_id=conv_id,
        call_id=call_id,
        turn_id=identity.turn_id,
        iteration_index=iteration,
        assistant_turn_at_ms=identity.assistant_turn_at_ms,
        model_variant_index=identity.model_variant_index,
    )
    if row is None or row.get("status") != TOOL_CALL_STATUS_COMPLETED:
        raise MCPToolError(-32602, _UNAVAILABLE)
    name = row.get("tool_name")
    result = row.get("result")
    if (
        not isinstance(name, str)
        or result is None
        or name not in context.tool_map
        or not skill_tool_is_permitted(request.skill_execution_context, name)
        or not can_read_retained_result(name, result)
    ):
        raise MCPToolError(-32602, _UNAVAILABLE)
    if name in ("convert_file", "read_image"):
        await require_tool_action(
            utility_tools, action=AccessAction.FILE_EXPLORER_READ, tool_name=name
        )
    budget = min(
        utility_tools.config.get_int("API.OPENAI.AGENTIC.TOOL_RESULT_PROMPT_MAX_CHARS"),
        utility_tools.config.get_int(
            "API.OPENAI.AGENTIC.TOOL_RESULT_PROMPT_MAX_TOTAL_CHARS_PER_TOOL_BLOCK"
        ),
    )
    return await utility_tools.prompt_token_counter.run_blocking(_page, result, offset, budget)
