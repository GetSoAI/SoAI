"""SoAI - Conversation tool schema discovery [backend/mcp/tools/tool_search.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.tool_schema_search import (
    TOOL_SCHEMA_SEARCH_MAX_QUERY_CHARACTERS,
    TOOL_SCHEMA_SEARCH_NAME,
    find_tool_schema_names,
)
from core.state.access import AccessAction
from core.types.json_value import coerce_json_dict
from mcp.tools.access_control import require_tool_action
from mcp.tools.argument_fields import reject_unexpected_parameters, require_bounded_string
from mcp.tools.error import MCPToolError
from mcp.tools.openai_owner_context import require_openai_conversation_owner

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("tool_search",)


async def tool_search(utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict) -> JSONDict:
    reject_unexpected_parameters(arguments, {"query"})
    query = require_bounded_string(
        arguments.get("query"),
        field="query",
        max_length=TOOL_SCHEMA_SEARCH_MAX_QUERY_CHARACTERS,
    )
    user_id = await require_tool_action(
        utility_tools, action=AccessAction.MCP_USE, tool_name=TOOL_SCHEMA_SEARCH_NAME
    )
    context = utility_tools.active_request_context.get(None)
    tool_context = context.mcp_tool_context if context is not None else None
    owner_user_id, owner_conv_id = require_openai_conversation_owner(
        utility_tools.runtime_sessions.current_owner_key(), tool_name=TOOL_SCHEMA_SEARCH_NAME
    )
    if (
        tool_context is None
        or tool_context.user_id != user_id
        or user_id != owner_user_id
        or tool_context.conv_id != owner_conv_id
    ):
        raise MCPToolError(-32603, "Tool discovery requires the current agent conversation.")
    definitions: dict[str, JSONDict] = {}
    for name, entry in tool_context.tool_map.items():
        if name == TOOL_SCHEMA_SEARCH_NAME and query != TOOL_SCHEMA_SEARCH_NAME:
            continue
        definition = coerce_json_dict(entry.get("definition"))
        if definition is None:
            raise MCPToolError(-32603, "The enabled tool definition is unavailable.")
        definitions[name] = definition
    loaded_tools = await utility_tools.prompt_token_counter.run_blocking(
        find_tool_schema_names, query, definitions
    )
    if not loaded_tools:
        return {
            "loaded_tools": [],
            "message": "No matching enabled tools found. Refine the query and try again.",
        }
    return {"loaded_tools": loaded_tools}
